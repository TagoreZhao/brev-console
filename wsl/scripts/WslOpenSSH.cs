// Console executable (not a .cmd shim): Remote-SSH needs transparent binary
// stdin/stdout, stderr and exit status. OpenSSH and all keys stay in WSL.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;

class WslOpenSSH {
    // Windows CommandLineToArgvW quoting, including trailing backslashes.
    static string Quote(string s) {
        // wsl.exe parses its own switches from the raw command line.
        if (s.Length > 0 && !Regex.IsMatch(s, @"[\s"" ]")) return s;
        return "\"" + Regex.Replace(Regex.Replace(s, "(\\\\*)\"", "$1$1\\\""), "(\\\\+)$", "$1$1") + "\"";
    }
    static string LinuxPath(string s) {
        if (Regex.IsMatch(s, @"^[A-Za-z]:[\\/]"))
            return "/mnt/" + Char.ToLowerInvariant(s[0]) + s.Substring(2).Replace('\\', '/');
        return s;
    }
    static int Main(string[] args) {
        string exe = Assembly.GetExecutingAssembly().Location;
        string distro = File.ReadAllText(Path.Combine(Path.GetDirectoryName(exe), "distro.txt")).Trim();
        bool scp = Path.GetFileNameWithoutExtension(exe).Equals("scp", StringComparison.OrdinalIgnoreCase);
        var argv = new List<string> { "-d", distro, "--exec", scp ? "/usr/bin/scp" : "/usr/bin/ssh" };
        for (int i = 0; i < args.Length; i++)
            argv.Add(scp || (i > 0 && (args[i-1] == "-F" || args[i-1] == "-i")) ? LinuxPath(args[i]) : args[i]);
        var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "wsl.exe"),
                                        String.Join(" ", argv.Select(Quote)));
        info.UseShellExecute = false;
        using (var child = Process.Start(info)) { child.WaitForExit(); return child.ExitCode; }
    }
}
