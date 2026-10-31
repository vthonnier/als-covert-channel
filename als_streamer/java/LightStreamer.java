import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Looper;

import java.lang.reflect.Method;

/**
 * Registers a SensorEventListener through the public SensorManager API and
 * prints "DATA:<epoch_ms>,<v0>,<v1>,..." lines on stdout.
 *
 * Runs as the adb shell user via app_process (no APK needed).
 * Args: [sensorType] (default 5 = Sensor.TYPE_LIGHT), [samplingPeriodUs] (default 200000).
 */
public class LightStreamer {
    public static void main(String[] args) throws Exception {
        final int type = args.length > 0 ? Integer.parseInt(args[0]) : Sensor.TYPE_LIGHT;
        final int periodUs = args.length > 1 ? Integer.parseInt(args[1]) : 200000;

        System.out.println("[INFO] Starting LightStreamer on device...");
        Looper.prepareMainLooper();

        // Obtain a system Context without an APK (hidden API, via reflection).
        Class<?> at = Class.forName("android.app.ActivityThread");
        Object thread = at.getMethod("systemMain").invoke(null);
        Context ctx = (Context) at.getMethod("getSystemContext").invoke(thread);

        SensorManager sm = (SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE);
        if (sm == null) {
            System.out.println("[ERROR] SensorManager is null!");
            return;
        }
        Sensor sensor = sm.getDefaultSensor(type);
        if (sensor == null) {
            System.out.println("[ERROR] Sensor type " + type + " not found!");
            return;
        }
        System.out.println("[INFO] Found sensor: " + sensor.getName() + " (" + sensor.getVendor() + ")");

        sm.registerListener(new SensorEventListener() {
            @Override
            public void onSensorChanged(SensorEvent e) {
                StringBuilder sb = new StringBuilder("DATA:").append(System.currentTimeMillis());
                for (float v : e.values) sb.append(',').append(v);
                System.out.println(sb);
                System.out.flush();
            }

            @Override
            public void onAccuracyChanged(Sensor s, int accuracy) { }
        }, sensor, periodUs);

        System.out.println("[READY] STREAMING_STARTED");
        System.out.flush();
        Looper.loop();
    }
}

