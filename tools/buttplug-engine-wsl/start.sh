#!/bin/bash
# Buttplug fork engine on the Realtek USB Bluetooth adapter (passed to WSL with usbipd). Run as root.
mkdir -p /mnt/wsl/fw/rtl_bt
cp -n /lib/firmware/rtl_bt/rtl8761bu_fw.bin /lib/firmware/rtl_bt/rtl8761bu_config.bin /mnt/wsl/fw/rtl_bt/
echo -n /mnt/wsl/fw > /sys/module/firmware_class/parameters/path
modprobe -r btusb 2>/dev/null; modprobe btusb
for i in $(seq 1 20); do [ -e /sys/class/bluetooth/hci0 ] && break; sleep 0.5; done
pgrep -x dbus-daemon >/dev/null || service dbus start >/dev/null 2>&1
pkill bluetoothd; sleep 0.5
nohup /usr/libexec/bluetooth/bluetoothd -n >/var/log/bluetoothd.log 2>&1 &
sleep 3
bluetoothctl power on
# a previous start (its restart loop and its engine) goes first, or two would fight over port 12345
for pid in $(pgrep -f "^(/usr)?/bin/(ba)?sh /home/lightsaber/buttplug-engine/start.sh"); do [ "$pid" != "$$" ] && kill "$pid" 2>/dev/null; done
pkill -x intiface-engine; sleep 0.5
cd /home/lightsaber/buttplug-engine
[ -f engine.log ] && [ $(stat -c %s engine.log) -gt 20000000 ] && mv -f engine.log engine.log.1
# The engine comes back by itself (user 2026-12-01: a short technical break must heal on its own). Before every start
# the BLE links BlueZ still holds are dropped: a toy still "connected" from the previous engine could not be taken over
# (InvalidEndpoint("rxblemodel")) and stayed away until it was switched off.
# BLE healer (user 2026-12-01: a machine switched off and on must come back by itself). The engine connects a toy only
# when BlueZ reports it as newly discovered; a toy that went away stays in BlueZ's cache, so when it is switched on again
# it is never "new" and never connected (the S2 at 11:22, gone for good). BlueZ can also keep a dead connection attempt
# ("Operation already in progress", InvalidEndpoint). So: a toy of user-device-config.json that BlueZ knows but that has
# not been connected for 20 s is removed from BlueZ; MultiFunPlayer's next scan (every 20 s while one is missing)
# discovers it afresh and the engine connects it.
heal_ble() {
  local macs mac info
  declare -A miss
  while sleep 10; do
    macs=$(grep -o 'dev_[0-9A-F_]\{17\}' user-device-config.json | sort -u | sed 's/^dev_//; s/_/:/g')
    for mac in $macs; do
      info=$(bluetoothctl info "$mac" 2>/dev/null)
      if echo "$info" | grep -q -E "Connected: yes|not available" || [ -z "$info" ]; then
        miss[$mac]=0                                      # connected, or not in BlueZ at all (switched off)
        continue
      fi
      miss[$mac]=$(( ${miss[$mac]:-0} + 1 ))
      if [ "${miss[$mac]}" -ge 2 ]; then
        bluetoothctl remove "$mac" >/dev/null 2>&1 && echo "$(date '+%F %T') BLE healer: cleared $mac (known to BlueZ, not connected for 20 s)" | tee -a engine.log
        miss[$mac]=-2                                     # give the next scan 40 s before judging it again
      fi
    done
  done
}
heal_ble &

while true; do
  for mac in $(bluetoothctl devices Connected 2>/dev/null | awk '{print $2}'); do
    bluetoothctl disconnect "$mac" >/dev/null 2>&1
  done
  ./intiface-engine --websocket-port 12345 --websocket-use-all-interfaces --use-bluetooth-le \
    --server-name ButtplugFork-Realtek --user-device-config-file /home/lightsaber/buttplug-engine/user-device-config.json --log info \
    2>&1 | tee -a /home/lightsaber/buttplug-engine/engine.log     # in the window and in engine.log
  echo "$(date '+%F %T') engine stopped (exit ${PIPESTATUS[0]}): starting again in 3 s" | tee -a /home/lightsaber/buttplug-engine/engine.log
  sleep 3
done
