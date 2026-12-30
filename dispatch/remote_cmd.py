"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Command lines sent to the worker PCs: launch of claude (`remote_command`, `job_launcher`) and stop script
(`stop_command`, read by `parse_stop`). Builds and reads text only: the SSH connections are made by runner.py."""
import base64
import gzip
import re
import shlex

import i18n

# ---------- stop on the remote machine (cancel_task, meeting_stop) ----------
# Incident of 2026-12-08 (1208-131759-298b): killing the host's ssh kills nothing on a Windows
# PC. OpenSSH for Windows (9.5p2) closes its session (sshd -R / -z) but lets `cmd.exe /c …` live
# and everything it launched (claude.exe included): the worker keeps modifying the repo. Checked on
# Windows. Stop through a second connection: processes whose command line carries a mark
# (MAESTRO_TASK=<id> set by the command, or claude's session id) and all their descendants, killed
# then searched again (up to 3 passes); what remains is reported.
TASK_MARK = "MAESTRO_TASK"
STOP_TIMEOUT = 60  # s for the whole stop connection
MARK_OK = re.compile(r"[\w-]{8,100}")  # task or session id: no space or quote, long enough

# Windows: encoded PowerShell (so the marks do not appear in clear in its own command line;
# it and its ancestors are excluded anyway). Descendants by ParentProcessId, child
# created after its parent (reused PID excluded). Output: MSTOP found=<n> left=<n> names=<…> leftnames=<…>.
STOP_PS = r"""$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8
$marks=@(%MARKS%);$me=@{};$found=@{};$left=@{}
function Snap{@(Get-CimInstance Win32_Process|Select-Object ProcessId,ParentProcessId,Name,CreationDate,CommandLine)}
function Tree($all){$kids=@{};foreach($p in $all){$k=[int]$p.ParentProcessId;if(-not $kids.ContainsKey($k)){$kids[$k]=@()};$kids[$k]+=$p}
$set=@{};$q=New-Object Collections.Queue
foreach($p in $all){$c=[string]$p.CommandLine;$i=[int]$p.ProcessId;if($me.ContainsKey($i)){continue}
foreach($m in $marks){if($c.Contains($m)){$set[$i]=$p;$q.Enqueue($p);break}}}
while($q.Count){$p=$q.Dequeue();foreach($c in @($kids[[int]$p.ProcessId])){if(-not $c){continue};$i=[int]$c.ProcessId
if($set.ContainsKey($i) -or $me.ContainsKey($i) -or $i -eq [int]$p.ProcessId){continue}
if($c.CreationDate -lt $p.CreationDate){continue};$set[$i]=$c;$q.Enqueue($c)}};$set}
$all=Snap;$by=@{};foreach($p in $all){$by[[int]$p.ProcessId]=$p};$x=[int]$PID
while($by.ContainsKey($x) -and -not $me.ContainsKey($x)){$me[$x]=1;$x=[int]$by[$x].ParentProcessId}
for($r=0;$r -le 3;$r++){if($r){$all=Snap};$set=Tree $all
if($set.Count -eq 0){break};if($r -eq 3){$left=$set;break}
foreach($p in $set.Values){$found[[int]$p.ProcessId]=$p.Name;Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue}
Start-Sleep -Milliseconds 1500}
$n=@($found.Values|Sort-Object -Unique) -join ',';$l=@($left.Values|ForEach-Object{$_.Name}|Sort-Object -Unique) -join ','
"MSTOP found=$($found.Count) left=$($left.Count) names=$n leftnames=$l"
"""

# Linux / macOS: script read by `sh -s` on its standard input (the marks are in no command
# line: awk reads them from the environment). TERM on the 1st pass, KILL afterwards.
STOP_SH = r"""MARKS='%MARKS%'; export MARKS
tree() { ps -eo pid=,ppid=,comm=,args= | awk -v self="$$" '
  BEGIN { n = split(ENVIRON["MARKS"], m, "\n") }
  { pid[NR] = $1; pp[NR] = $2; nm[NR] = $3
    for (i = 1; i <= n; i++) if (m[i] != "" && $1 != self && index($0, m[i])) in_[$1] = 1 }
  END { do { ch = 0
             for (j = 1; j <= NR; j++) if (!(pid[j] in in_) && (pp[j] in in_) && pid[j] != self) { in_[pid[j]] = 1; ch = 1 }
        } while (ch)
        for (j = 1; j <= NR; j++) if (pid[j] in in_) print pid[j], nm[j] }'; }
found=""; left=""; r=0
while [ $r -le 3 ]; do
  set=$(tree); [ -n "$set" ] || break
  if [ $r -eq 3 ]; then left=$set; break; fi
  found="$found
$set"
  sig=TERM; [ $r -gt 0 ] && sig=KILL
  kill -$sig $(printf '%s\n' "$set" | awk '{print $1}') 2>/dev/null
  sleep 1.5; r=$((r + 1))
done
cnt() { printf '%s\n' "$1" | awk 'NF { print $1 }' | sort -u | wc -l | tr -d ' '; }
names() { printf '%s\n' "$1" | awk 'NF { print $2 }' | sort -u | paste -sd, -; }
echo "MSTOP found=$(cnt "$found") left=$(cnt "$left") names=$(names "$found") leftnames=$(names "$left")"
"""


def stop_marks(task_id: str, session_id: str | None) -> list[str]:
    """Marks of a task: MAESTRO_TASK=<id> (command line of the remote shell) and the session id
    (command line of claude: tasks launched before the mark, kill_tree launcher)."""
    for v in (task_id, session_id or "x" * 8):
        if not MARK_OK.fullmatch(v or ""):
            raise ValueError(i18n.t("core.marque_d_arret_invalide", repr(v)))
    return [f"{TASK_MARK}={task_id}"] + ([session_id] if session_id else [])


def stop_command(machine: dict, marks: list[str]) -> tuple[str, str | None]:
    """(remote command, standard input) of the stop script, depending on the machine's shell."""
    if machine.get("shell", "posix") in ("cmd", "powershell"):
        ps = STOP_PS.replace("%MARKS%", ",".join("'" + m + "'" for m in marks))
        return ("powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "
                + base64.b64encode(ps.encode("utf-16-le")).decode(), None)
    return "sh -s", STOP_SH.replace("%MARKS%", "\n".join(marks))


def parse_stop(text: str) -> dict | None:
    m = re.search(r"^MSTOP found=(\d+) left=(\d+) names=(.*?) leftnames=(.*?)\s*$", text or "", re.M)
    if not m:
        return None
    split = lambda s: [x for x in s.split(",") if x]
    return {"found": int(m.group(1)), "left": int(m.group(2)), "names": split(m.group(3)),
            "left_names": split(m.group(4))}


# Process tree of a Windows task (machine "kill_tree": true): a PowerShell launcher places itself
# in a KILL_ON_JOB_CLOSE Job Object then launches claude (inherited handles: stdin = prompt, stdout =
# stream); when the launcher ends (end of claude, or SSH session cut), Windows kills everything that the
# task launched, and nothing else. Not verified on a PC (docs/tasks.md).
JOB_CS = (
    "using System;using System.Runtime.InteropServices;public static class MJob{"
    "[StructLayout(LayoutKind.Sequential)]struct B{public long a,b;public uint f;public UIntPtr c,d;public uint e;"
    "public UIntPtr g;public uint h,i;}[StructLayout(LayoutKind.Sequential)]struct I{public ulong a,b,c,d,e,f;}"
    "[StructLayout(LayoutKind.Sequential)]struct E{public B b;public I i;public UIntPtr p,q,r,s;}"
    "[DllImport(\"kernel32.dll\")]static extern IntPtr CreateJobObject(IntPtr a,string n);"
    "[DllImport(\"kernel32.dll\")]static extern bool SetInformationJobObject(IntPtr j,int c,ref E i,uint l);"
    "[DllImport(\"kernel32.dll\")]static extern bool AssignProcessToJobObject(IntPtr j,IntPtr p);"
    "[DllImport(\"kernel32.dll\")]static extern IntPtr GetCurrentProcess();"
    "public static IntPtr Make(){IntPtr j=CreateJobObject(IntPtr.Zero,null);E x=new E();x.b.f=0x2000;"
    "if(!SetInformationJobObject(j,9,ref x,(uint)Marshal.SizeOf(x))||!AssignProcessToJobObject(j,GetCurrentProcess()))"
    "throw new Exception(\"job \"+Marshal.GetLastWin32Error());return j;}}"
)


def win_arg(a: str) -> str:
    """Argument for CommandLineToArgvW (MSVCRT rules)."""
    if a and not any(c in a for c in ' \t"'):
        return a
    out, bs = '"', 0
    for c in a:
        if c == "\\":
            bs += 1
            continue
        out += "\\" * (bs * 2 + 1 if c == '"' else bs) + c
        bs = 0
    return out + "\\" * (bs * 2) + '"'


def job_launcher(claude: str, path: str, args: list[str], env: dict) -> str:
    """Windows command: encoded PowerShell launcher (Job Object, see JOB_CS)."""
    ps_q = lambda s: "'" + s.replace("'", "''") + "'"
    line = " ".join(win_arg(a) for a in args)
    ps = (
        "$ErrorActionPreference='Stop';"
        + "".join(f"$env:{k}={ps_q(v)};" for k, v in env.items())
        + f"Set-Location -LiteralPath {ps_q(path)};Add-Type -TypeDefinition {ps_q(JOB_CS)};$j=[MJob]::Make();"
        f"$c=(Get-Command {ps_q(claude)} -CommandType Application | Select-Object -First 1).Source;"
        f"$a={ps_q(line)};if($c -match '\\.(cmd|bat)$'){{$a='/d /s /c \"\"'+$c+'\" '+$a+'\"';$c=$env:ComSpec}};"
        "$i=New-Object Diagnostics.ProcessStartInfo $c,$a;$i.UseShellExecute=$false;"
        "$p=[Diagnostics.Process]::Start($i);$p.WaitForExit();exit $p.ExitCode"
    )
    # Gzipped script behind a short bootstrap: -EncodedCommand is base64 of UTF-16 (x2.7) and cmd.exe stops at 8191
    # characters; JOB_CS and the JSON of --agents alone would come close (checked with Windows PowerShell 5.1)
    z = base64.b64encode(gzip.compress(ps.encode("utf-8"), mtime=0)).decode()
    boot = ("$z=New-Object IO.Compression.GZipStream((New-Object IO.MemoryStream(,[Convert]::FromBase64String("
            f"'{z}'))),[IO.Compression.CompressionMode]::Decompress);"
            "iex (New-Object IO.StreamReader($z,[Text.Encoding]::UTF8)).ReadToEnd()")
    return "powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand " + \
        base64.b64encode(boot.encode("utf-16-le")).decode()


def remote_command(machine: dict, path: str, args: list[str], env: dict | None = None) -> str:
    """Command line run by the remote login shell. The prompt goes through stdin.
    env = variables set for claude only (WORKER_ENV)."""
    claude = machine.get("claude", "claude")
    shell = machine.get("shell", "posix")
    env = env or {}
    if shell in ("cmd", "powershell") and machine.get("kill_tree"):
        return job_launcher(claude, path, args, env)
    if shell == "cmd":  # an argument with " (JSON of --agents): MSVCRT escaping, checked through cmd.exe
        q = lambda s: win_arg(s) if '"' in s else '"' + s + '"'
        sets = "".join(f'set "{k}={v}" && ' for k, v in env.items())
        return f"cd /d {q(path)} && {sets}{claude} " + " ".join(q(a) for a in args)
    if shell == "powershell":
        q = lambda s: "'" + s.replace("'", "''") + "'"
        # Windows PowerShell 5.1 hands a native program its " unescaped: MSVCRT escaping inside the quotes
        # (checked on 2026-12-18; PowerShell 7.3+ escapes by itself, not supported here)
        qa = lambda s: q(win_arg(s)[1:-1]) if '"' in s else q(s)
        sets = "".join(f"$env:{k}={q(v)}; " for k, v in env.items())
        return f"Set-Location {q(path)}; {sets}& {claude} " + " ".join(qa(a) for a in args)
    sets = "".join(f"{k}={shlex.quote(v)} " for k, v in env.items())
    return f"cd {shlex.quote(path)} && {sets}{claude} " + " ".join(shlex.quote(a) for a in args)
