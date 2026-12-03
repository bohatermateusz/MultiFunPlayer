"""The conversation modes and the switch between them (F7).

classic - what the tool always did: an utterance is recorded whole, transcribed, answered, spoken.
live    - speech recognition as you speak (OpenAI Realtime), the safe word and plain commands run from the partial
          transcript, a request to her starts her thinking early, her answer is streamed sentence by sentence into a
          websocket voice. Target: her first word ~1-1.5 s after your last.
agents  - ElevenLabs Agents (see agents.py): one audio stream both ways, our persona as the agent's own LLM.
Every loop has start() / stop(); the manager swaps them without restarting the tool."""
import array
import math
import queue
import json
import threading
import time

from tts import TtsError


class SentenceStream:
    """sentences pushed by the answer stream, read by the voice; close() ends it"""

    def __init__(self):
        self.q = queue.Queue()
        self.closed = False

    def push(self, text):
        if text:
            self.q.put(text)

    def close(self):
        self.closed = True
        self.q.put(None)

    def __iter__(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            yield item

    def text(self):
        return ""


class ClassicLoop:
    """the old loop (audio.listen_segments -> transcribe -> handle), run in a thread so that it can be stopped"""

    def __init__(self, listen, process, log=print):
        self.listen, self.process, self.log = listen, process, log
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            for pcm in self.listen(lambda: self._stop.is_set()):
                if self._stop.is_set():
                    break
                self.process(pcm)
        except Exception as e:
            self.log(f"  classic loop stopped: {e}")

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(3.0)


class LiveLoop:
    """Realtime transcription + streamed answers. mic(rate, on_block, stop) opens the microphone and calls on_block(pcm)
    for every block until stop() is true (sounddevice in the tool, a fake in the tests)."""

    def __init__(self, controller, stt, mic, voice, ws_speaker=None, fallback_transcribe=None, detector=None,
                 headphones=True, muted=lambda: False, speculative=True, interrupt_on_speech=True, log=print, rate=24000,
                 reject=None, safe_word_margin_db=None):
        self.c, self.stt, self.mic, self.voice, self.ws = controller, stt, mic, voice, ws_speaker
        # reject(text) -> True for a speech-to-text hallucination (the model writing out its own prompt on noise):
        # such a text never runs anything, neither as a partial nor as the final transcript
        self.reject = reject or (lambda text: False)
        self.fallback_transcribe, self.detector = fallback_transcribe, detector
        self.headphones, self.muted, self.speculative, self.interrupt_on_speech = headphones, muted, speculative, interrupt_on_speech
        self.log, self.rate = log, rate
        # the safe word counts only when it was said clearly: the loudest moment of the last seconds must stand
        # safe_word_margin_db above the room's noise (a "trąbka" the model makes up from noise is never that loud)
        self.safe_word_margin_db = safe_word_margin_db
        self._levels = []                 # (time, dB) of every microphone block of the last LEVEL_KEEP seconds
        self._unclear_logged = None
        self._stop = threading.Event()
        self._spec = {}                   # turn id -> {"text", "answer"|"error", "thread"}
        # the watchdog (2026-11-26, 11:52: she went on talking for 30 minutes and heard nothing): the local detector
        # hears every utterance too; one the realtime session gave no sign of within deaf_seconds is transcribed by
        # the batch model, and after deaf_restart of them in a row the session is connected again
        self.deaf_seconds, self.deaf_restart, self.mic_retry = 4.0, 2, 2.0
        self._unheard = None              # (segment, started, deadline) waiting for a sign of the realtime session
        self._missed = 0
        self._lock = threading.Lock()
        self.last_outcome = None
        stt.on_partial, stt.on_final = self.on_partial, self.on_final
        stt.on_speech_start = self.on_speech_start
        stt.on_speech_stop = self.on_speech_stop
        stt.on_error = lambda err: self.account_trouble(json.dumps(err, ensure_ascii=False) if not isinstance(err, str) else err)

    # ---- microphone ------------------------------------------------------------------------------------
    def start(self):
        self._stop.clear()
        self.stt.start()
        threading.Thread(target=self._mic_loop, daemon=True).start()

    def _mic_loop(self):
        """the microphone, opened again whenever its stream ends or fails (a device that went away, a driver error):
        before, the thread died without a word and she heard nothing until the tool was restarted"""
        while not self._stop.is_set():
            try:
                self.mic(self.rate, self.on_block, lambda: self._stop.is_set())
            except Exception as e:
                self.log(f"  microphone failed: {e} - opening it again")
            if self._stop.wait(self.mic_retry):
                break

    def stop(self):
        self._stop.set()
        self.stt.stop()

    LEVEL_KEEP = 20.0                     # seconds of levels kept: the noise floor is a low percentile of them
    LEVEL_PEAK = 3.0                      # seconds back in which the word itself was said

    @staticmethod
    def level_db(pcm):
        samples = array.array("h", pcm[:len(pcm) - len(pcm) % 2])
        if not samples:
            return -120.0
        rms = math.sqrt(sum(s * s for s in samples) / len(samples))
        return 20 * math.log10(max(rms, 1.0) / 32768.0)

    def _note_level(self, pcm):
        if self.safe_word_margin_db is None:
            return
        now = time.monotonic()
        self._levels.append((now, self.level_db(pcm)))
        while self._levels and now - self._levels[0][0] > self.LEVEL_KEEP:
            self._levels.pop(0)

    def said_clearly(self):
        """-> (ok, dB above the noise floor); ok when there is nothing to judge by (no levels yet, the gate is off)"""
        if self.safe_word_margin_db is None or len(self._levels) < 10:
            return True, None
        now = time.monotonic()
        recent = [db for t, db in self._levels if now - t <= self.LEVEL_PEAK]
        floor = sorted(db for _, db in self._levels)[len(self._levels) // 5]
        above = (max(recent) if recent else -120.0) - floor
        return above >= self.safe_word_margin_db, above

    def on_block(self, pcm):
        if self.muted():
            return
        self._note_level(pcm)
        sent = self.stt.send_audio(pcm)
        if self.detector is None or self.fallback_transcribe is None:
            return
        import numpy as np
        now = time.monotonic()
        was = self.detector.in_speech
        segment = self.detector.feed(np.frombuffer(pcm, dtype=np.int16))
        if self.detector.in_speech and not was:
            self._speech_at = now
            if not sent:
                self.on_speech_start()
        elif was and not self.detector.in_speech and not sent:
            self.on_speech_stop()
        if not sent:
            # the realtime session is down: the local detector cuts utterances and the batch model transcribes them
            self._unheard = None
            if segment:
                self._transcribe_locally(segment)
            return
        if segment:
            self._unheard = (segment, getattr(self, "_speech_at", now), now + self.deaf_seconds)
        if self._unheard is not None:
            segment, started, deadline = self._unheard
            if getattr(self.stt, "last_event", 0.0) >= started - 1.0:
                self._unheard, self._missed = None, 0       # the realtime session heard it
            elif now >= deadline:
                self._unheard = None
                self._missed += 1
                self.log(f"  realtime stt gave no sign of an utterance ({self._missed} in a row): transcribing it here")
                if self._missed >= self.deaf_restart:
                    self._missed = 0
                    self.log("  realtime stt: deaf - connecting again")
                    try:
                        self.stt.restart()
                    except Exception:
                        pass
                threading.Thread(target=self._transcribe_locally, args=(segment,), daemon=True).start()

    def _transcribe_locally(self, segment):
        try:
            text = self.fallback_transcribe(segment)
        except Exception as e:
            self.log(f"  speech-to-text failed: {e}")
            self.account_trouble(str(e))
            return
        if text:
            self.on_final("local-%d" % int(time.time() * 1000), text)

    def account_trouble(self, error):
        """the recognition's account has no credits left / the key is refused: she cannot hear him, and says so (once
        in ten minutes) instead of talking on as if nothing happened - 2026-11-26 11:52: "credit_balance_exhausted",
        30 minutes of her lines into silence"""
        low = str(error).lower()
        if not any(k in low for k in ("insufficient_quota", "credit", "billing", "http 401", "invalid_api_key")):
            return False
        now = time.monotonic()
        if now - getattr(self, "_trouble_said", -1e9) < 600:
            return True
        self._trouble_said = now
        self.log("  !!! THE SPEECH RECOGNITION ACCOUNT (OpenAI) REFUSES: no credits left or a bad key - she cannot hear you")
        pl = getattr(self.c, "language", "pl") == "pl"
        line = ("Skarbie, nie słyszę cię. Konto do rozpoznawania mowy nie ma już środków. Doładuj je, wtedy znów cię usłyszę."
                if pl else "Sweetheart, I cannot hear you. The speech recognition account is out of credits. Top it up.")
        try:
            self.c.say_now(line, always_voice=True, kind="alarm")
        except Exception:
            pass
        return True

    # ---- events from the recognition ------------------------------------------------------------------
    def on_speech_start(self):
        try:
            self.c.heard_voice()            # her narration waits until you are done
        except AttributeError:
            pass
        if self.headphones and self.interrupt_on_speech:
            self.voice.interrupt()          # only with live.interrupt_on_speech: by default your voice never cuts her off

    def on_speech_stop(self):
        try:
            self.c.voice_stopped()          # your pause: the moment for her script line
        except AttributeError:
            pass

    def _screen(self, text):
        """the text to act on: a hallucination is dropped (None), except that the safe word in it still stops everything;
        the safe word said too quietly to stand out of the room's noise is dropped too (the model guessed it)"""
        if self.c.mentions_safe_word(text):
            ok, above = self.said_clearly()
            if not ok:
                if self._unclear_logged != text:
                    self._unclear_logged = text
                    self.log(f'  "{text}" -> ignored (safe word not said clearly: {above:.0f} dB above the noise, '
                             f'needs {self.safe_word_margin_db:g})')
                    try:
                        self.c.log_dropped(text, f"safe word not said clearly ({above:.0f} dB above the noise)")
                    except AttributeError:
                        pass
                return None
        if not self.reject(text):
            return text
        if self.c.mentions_safe_word(text):
            halt = next((i for i in self.c.intents if i.id == "halt" and i.phrases), None)
            return halt.phrases[0] if halt else None
        return None

    def on_partial(self, item, text):
        text = self._screen(text)
        if text is None:
            return
        try:
            result = self.c.handle_partial(item, text)
        except Exception as e:
            self.log(f"  partial failed: {e}")
            return
        if result is None:
            return
        if hasattr(result, "status"):
            self.log(f'  "{text}" (partial) -> {result.status} [{result.intent}]')
            self.last_outcome = result
            return
        if self.speculative and self.c.persona is not None:
            self._speculate(item, text, result)

    def _speculate(self, item, text, need):
        rec = {"text": text, "answer": None}
        with self._lock:
            self._spec[item] = rec

        def run():
            try:
                rec["answer"] = self.c.persona.respond(need.transcript, self.c.intents, [i.id for i in self.c.intents if i.improvise],
                                                       need.state, need.history)
            except Exception as e:
                rec["answer"] = (e, need.plain)
        rec["thread"] = threading.Thread(target=run, daemon=True)
        rec["thread"].start()

    def on_final(self, item, text):
        with self._lock:
            spec = self._spec.pop(item, None)
        heard, text = text, self._screen(text)
        if text is None:
            self.log(f'  "{heard[:60]}..." -> ignored (speech-to-text hallucination)')
            try:
                self.c.log_dropped(heard, "speech-to-text hallucination")
            except AttributeError:
                pass
            return None
        kind, result = self.c.prepare(text) if not self.c._consumed.get(item) else ("outcome", self.c.handle_final(item, text))
        if kind == "outcome":
            self.last_outcome = result
            self.log(f'  "{text}" -> {result.status}' + (f" [{result.intent}]" if result.intent else ""))
            return result
        if kind == "llm":
            o = self.c.finish_llm(text, result)
            self.last_outcome = o
            return o
        need = result
        if spec is not None and spec.get("thread") is not None and self.c.speculation_fits(spec["text"], text):
            spec["thread"].join(8.0)
            if spec["answer"] is not None and not isinstance(spec["answer"], tuple):
                o = self.c.finish_persona(text, spec["answer"])
                o.extra["speculative"] = True
                self.last_outcome = o
                self.log(f'  "{text}" -> {o.status} (speculative)')
                return o
        return self._stream_answer(text, need)

    def _stream_answer(self, text, need):
        c = self.c
        stream = SentenceStream()
        started = {"v": False}
        spoken = {"text": ""}

        def speak_sentence(sentence, meta, final):
            if sentence:
                spoken["text"] += (" " if spoken["text"] else "") + sentence
                stream.push(sentence + " ")
                if not started["v"] and self.ws is not None:
                    started["v"] = True
                    gen = self.ws.say_stream(iter(stream), meta, stop=lambda: self.voice._stop)
                    self.voice.say(None, meta.get("stage", 0), meta, stream=_fallback_line(gen, lambda: spoken["text"]))
            if final:
                stream.close()
                if not started["v"] and spoken["text"]:
                    self.voice.say(spoken["text"], meta.get("stage", 0), meta)     # no websocket voice: the ordinary one
        try:
            events = c.persona.respond_stream(need.transcript, c.intents, [i.id for i in c.intents if i.improvise], need.state, need.history)
        except Exception:
            events = iter(())
        o = c.handle_streamed(text, events, speak_sentence, need)
        self.last_outcome = o
        self.log(f'  "{text}" -> {o.status}' + (f" [{o.intent}]" if o.intent else "") + (" (streamed)" if o.extra.get("streamed") else ""))
        return o


def _fallback_line(gen, whole_text):
    """a chunk stream that, failing before any sound, raises TtsError so that Voice speaks the whole line instead"""
    got = False
    try:
        for chunk in gen:
            got = True
            yield chunk
    except TtsError:
        if got:
            return
        raise


class ConversationManager:
    """holds the loops by mode name; switch(mode) stops the current one and starts the next"""

    def __init__(self, loops, mode="classic", on_switch=None, log=print):
        self.loops, self.mode, self.on_switch, self.log = loops, mode, on_switch, log
        self.current = None
        self.order = [m for m in ("classic", "live", "agents") if m in loops]

    def start(self):
        self.switch(self.mode, announce=False)

    def switch(self, mode, announce=True):
        if mode not in self.loops:
            self.log(f"  mode {mode}: not available")
            return False
        if self.current is not None:
            try:
                self.current.stop()
            except Exception as e:
                self.log(f"  stopping {self.mode}: {e}")
        self.mode, self.current = mode, self.loops[mode]
        self.current.start()
        self.log(f"  conversation mode: {mode}")
        if announce and self.on_switch:
            self.on_switch(mode)
        return True

    def next(self):
        i = self.order.index(self.mode) if self.mode in self.order else -1
        return self.switch(self.order[(i + 1) % len(self.order)])
