import sys, time, serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM4"
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0
cmds = sys.argv[3:] 

s = serial.Serial(port, 115200, timeout=0.1)
# classic CH340 autoreset: EN = !RTS, IO0 = !DTR
s.dtr = False          # IO0 high -> normal boot
s.rts = True           # EN low -> hold in reset
time.sleep(0.2)
s.reset_input_buffer()
s.rts = False          # release reset
t0 = time.time()
sent_at = []
while time.time() - t0 < secs:
    d = s.read(4096)
    if d:
        sys.stdout.write(d.decode("utf-8", "replace"))
        sys.stdout.flush()
    schedule = []
    for k, c in enumerate(cmds):
        if "@" in c:
            cmd, t = c.split("@", 1)
            schedule.append((float(t), cmd))
        else:
            schedule.append((secs * (k + 1) / (len(cmds) + 1), c))
    for i, (at, cmd) in enumerate(schedule):
        if at <= time.time() - t0 and i not in sent_at:
            s.write(cmd.encode() + b"\n")
            sent_at.append(i)
            print("\n>>> sent:", cmd)
s.close()
print("\n=== capture end ===")
