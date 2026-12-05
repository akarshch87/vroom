using System;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;

internal static class PlayerHost
{
    [DllImport("user32.dll")]
    private static extern bool SetProcessDpiAwarenessContext(IntPtr context);

    [DllImport("user32.dll")]
    private static extern bool MoveWindow(IntPtr window, int x, int y, int width, int height, bool redraw);

    private static readonly CultureInfo Culture = CultureInfo.InvariantCulture;

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 2)
            return 2;
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); }
        catch (EntryPointNotFoundException) { }
        var dispatcher = Dispatcher.CurrentDispatcher;
        var parameters = new HwndSourceParameters("vroom video", 1, 1);
        parameters.ParentWindow = new IntPtr(long.Parse(args[0], Culture));
        parameters.WindowStyle = 0x50000000; // WS_CHILD | WS_VISIBLE
        var source = new HwndSource(parameters);
        var media = new MediaElement
        {
            LoadedBehavior = MediaState.Manual,
            UnloadedBehavior = MediaState.Close,
            ScrubbingEnabled = true,
            Stretch = Stretch.Uniform,
            Focusable = false
        };
        var layer = new Grid { Background = Brushes.Black };
        var hud = new ReplayHud { IsHitTestVisible = false };
        layer.Children.Add(media);
        layer.Children.Add(hud);
        source.RootVisual = layer;
        double duration = 0;
        bool loaded = false;
        bool playing = false;
        double lastRate = 1;
        DateTime lastSeek = DateTime.MinValue;
        media.MediaOpened += delegate
        {
            loaded = true;
            duration = media.NaturalDuration.HasTimeSpan ? media.NaturalDuration.TimeSpan.TotalSeconds : 0;
            media.Pause();
            Console.WriteLine("READY " + duration.ToString("R", Culture));
        };
        media.MediaFailed += delegate(object sender, ExceptionRoutedEventArgs error)
        {
            loaded = false;
            Console.WriteLine("ERROR " + error.ErrorException.Message.Replace('\r', ' ').Replace('\n', ' '));
        };
        media.MediaEnded += delegate { playing = false; };

        var input = new Thread(delegate()
        {
            string line;
            while ((line = Console.ReadLine()) != null)
            {
                string[] fields = line.Split(' ');
                if (fields[0] == "quit")
                    break;
                dispatcher.BeginInvoke(new Action(delegate
                {
                    if (fields[0] == "size" && fields.Length == 3)
                        MoveWindow(source.Handle, 0, 0, int.Parse(fields[1]), int.Parse(fields[2]), true);
                    if (fields[0] == "hud")
                        hud.Update(fields);
                    if (fields[0] != "sync" || fields.Length != 5 || !loaded)
                        return;
                    double target = double.Parse(fields[1], Culture);
                    bool shouldPlay = fields[2] == "1";
                    double rate = double.Parse(fields[3], Culture);
                    bool force = fields[4] == "1";
                    double upper = duration > 0 ? Math.Max(0, duration - 0.035) : target;
                    double position = Math.Max(0, Math.Min(target, upper));
                    if (!shouldPlay && playing)
                        media.Pause();
                    if (rate != lastRate)
                    {
                        lastRate = rate;
                        media.SpeedRatio = rate;
                    }
                    bool outOfSync = Math.Abs(media.Position.TotalSeconds - position) > 0.40 &&
                                     DateTime.UtcNow - lastSeek > TimeSpan.FromMilliseconds(800);
                    if (force || (shouldPlay && outOfSync))
                    {
                        media.Position = TimeSpan.FromSeconds(position);
                        lastSeek = DateTime.UtcNow;
                    }
                    if (shouldPlay && !playing)
                        media.Play();
                    playing = shouldPlay;
                    Console.WriteLine("POSITION " + media.Position.TotalSeconds.ToString("R", Culture));
                }));
            }
            dispatcher.BeginInvokeShutdown(DispatcherPriority.Normal);
        });
        input.IsBackground = true;
        input.Start();
        media.Source = new Uri(args[1], UriKind.Absolute);
        media.Play();
        Dispatcher.Run();
        media.Close();
        source.Dispose();
        return 0;
    }
}

internal sealed class ReplayHud : FrameworkElement
{
    private static readonly CultureInfo Culture = CultureInfo.InvariantCulture;
    private static readonly Brush Panel = Brush(215, 17, 31, 37);
    private static readonly Brush Background = Brush(255, 63, 85, 89);
    private static readonly Brush Mint = Brush(255, 120, 236, 204);
    private static readonly Brush Pink = Brush(255, 255, 111, 153);
    private static readonly Brush Muted = Brush(255, 195, 221, 218);
    private static readonly Typeface Numbers = new Typeface("Bahnschrift");
    private double[] readings;

    public void Update(string[] fields)
    {
        readings = null;
        if (fields.Length == 8)
        {
            readings = new double[7];
            for (int i = 0; i < readings.Length; i++)
                if (!double.TryParse(fields[i + 1], NumberStyles.Float, Culture, out readings[i]))
                    readings[i] = double.NaN;
        }
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext drawing)
    {
        if (readings == null || ActualWidth < 120 || ActualHeight < 100)
            return;
        double scale = Math.Max(0.54, Math.Min(1.5, Math.Min(ActualWidth / 560, ActualHeight / 320)));
        double width = 342 * scale, height = 86 * scale;
        if (ActualWidth < width + 20 * scale)
            return;
        drawing.PushTransform(new TranslateTransform((ActualWidth - width) / 2, ActualHeight - height - 12 * scale));
        drawing.PushTransform(new ScaleTransform(scale, scale));
        drawing.DrawRoundedRectangle(Panel, null, new Rect(0, 0, 342, 86), 13, 13);
        double maxRpm = double.IsNaN(readings[3]) || readings[3] <= 0 ? 10000 : readings[3];
        double revs = double.IsNaN(readings[2]) ? 0 : Math.Max(0, Math.Min(1, readings[2] / maxRpm));
        Arc(drawing, 49, 43, 29, 1, Background);
        Arc(drawing, 49, 43, 29, revs, revs >= 0.88 ? Pink : Mint);
        DrawText(drawing, Number(readings[0]), 29, 23, 24, Brushes.White);
        DrawText(drawing, "MPH", 40, 52, 9, Muted);
        DrawText(drawing, "GEAR", 103, 16, 10, Muted);
        DrawText(drawing, Number(readings[1]), 103, 31, 25, Mint);
        DrawText(drawing, Number(readings[2]) + " RPM", 160, 13, 12, Brushes.White);
        for (int i = 0; i < 10; i++)
            Bar(drawing, 160 + i * 16.4, 31, 13, revs * 10 - i, i >= 8 ? Pink : Mint);
        DrawText(drawing, "THROTTLE", 160, 48, 9, Muted);
        DrawText(drawing, "BRAKE", 246, 48, 9, Muted);
        Bar(drawing, 160, 65, 75, readings[4] / 100, Mint);
        Bar(drawing, 246, 65, 77, readings[5] / 100, Pink);
        if (!double.IsNaN(readings[6]))
        {
            drawing.DrawRoundedRectangle(Background, null, new Rect(102, 67, 35, 3), 1, 1);
            double steering = Math.Max(-1, Math.Min(1, readings[6] / 100));
            drawing.DrawEllipse(Mint, null, new Point(119.5 + steering * 17.5, 68.5), 3.5, 3.5);
        }
        drawing.Pop();
        drawing.Pop();
    }

    private static void Bar(DrawingContext drawing, double x, double y, double width, double fraction, Brush fill)
    {
        drawing.DrawRoundedRectangle(Background, null, new Rect(x, y, width, 5), 2, 2);
        if (!double.IsNaN(fraction) && fraction > 0)
            drawing.DrawRoundedRectangle(fill, null, new Rect(x, y, width * Math.Min(1, fraction), 5), 2, 2);
    }

    private static void Arc(DrawingContext drawing, double x, double y, double radius,
                            double fraction, Brush fill)
    {
        if (fraction <= 0)
            return;
        const double start = Math.PI * 0.75;
        double sweep = Math.PI * 1.5 * fraction;
        var size = new Size(radius, radius);
        var curve = new StreamGeometry();
        using (StreamGeometryContext context = curve.Open())
        {
            context.BeginFigure(new Point(x + radius * Math.Cos(start), y + radius * Math.Sin(start)), false, false);
            context.ArcTo(new Point(x + radius * Math.Cos(start + sweep), y + radius * Math.Sin(start + sweep)),
                          size, 0, sweep > Math.PI, SweepDirection.Clockwise, true, false);
        }
        drawing.DrawGeometry(null, new Pen(fill, 4), curve);
    }

    private void DrawText(DrawingContext drawing, string text, double x, double y, double size, Brush fill)
    {
        drawing.DrawText(new FormattedText(text, Culture, FlowDirection.LeftToRight, Numbers, size, fill,
                                           VisualTreeHelper.GetDpi(this).PixelsPerDip),
                         new Point(x, y));
    }

    private static string Number(double value)
    {
        return double.IsNaN(value) ? "—" : value.ToString("N0", Culture);
    }

    private static Brush Brush(byte alpha, byte red, byte green, byte blue)
    {
        var brush = new SolidColorBrush(Color.FromArgb(alpha, red, green, blue));
        brush.Freeze();
        return brush;
    }
}
