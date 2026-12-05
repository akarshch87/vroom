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
        string studio = Path.Combine(root, @"app\release\vroom-win32-x64\vroom.exe");
        bool background = Array.IndexOf(args, "--background") >= 0;
        if (File.Exists(studio))
        {
            try
            {
                var start = new ProcessStartInfo
                {
                    FileName = studio,
                    Arguments = background ? "--background" : "",
                    WorkingDirectory = root,
                    UseShellExecute = false
                };
                start.EnvironmentVariables["VROOM_DATA_DIR"] = root;
                start.EnvironmentVariables["VROOM_ROOT_LAUNCHER"] = "1";
                Process.Start(start);
            }
            catch (Exception error)
            {
                MessageBox.Show(error.Message, "Unable to start vroom", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return;
        }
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
                Arguments = "\"" + script + "\"" + (background ? " --background" : ""),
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
