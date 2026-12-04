"""An inert process for testing PowerShell stand process handling."""

FAKE_PROCESS = r"""
Add-Type @'
public sealed class StandTestProcess : System.Diagnostics.Process {
    public new int Id { get; set; }
    public new bool HasExited { get; set; }
    public new int ExitCode { get { return 0; } }
    public new System.IntPtr Handle { get { return System.IntPtr.Zero; } }
    public bool Stuck { get; set; }
    public bool ExitOnKill { get; set; }
    public System.Collections.Generic.List<string> Calls;
    public new void Kill() {
        Calls.Add("kill " + Id);
        if (ExitOnKill) { HasExited = true; throw new System.InvalidOperationException("gone"); }
    }
    public new bool WaitForExit(int milliseconds) {
        Calls.Add("wait " + Id + " " + milliseconds);
        if (Stuck) return false;
        HasExited = true;
        return true;
    }
}
'@
$events = [Collections.Generic.List[string]]::new()
function New-TestProcess([int]$Id) {
    $p = [StandTestProcess]::new()
    $p.Id = $Id
    $p.Calls = $events
    $p
}
"""
