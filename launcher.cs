using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class VroomLauncher
{
    [STAThread]
    private static void Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string script = Path.Combine(root, "desktop.py");
        if (!File.Exists(script))
        {
            MessageBox.Show("The vroom application files are missing.", "vroom", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = "pythonw.exe",
                Arguments = "\"" + script + "\"" + (Array.IndexOf(args, "--background") >= 0 ? " --background" : ""),
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            });
        }
        catch (Exception error)
        {
            MessageBox.Show("Unable to start vroom. Python 3.10 or later must be on PATH.\n\n" + error.Message,
                "vroom", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
