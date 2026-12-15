// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.view.View;

import java.io.File;
import java.io.FileOutputStream;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;

/**
 * Renders the Activity to a PNG with the real Android framework, on a JVM.
 *
 * <p>This is not a screenshot from a phone and the files it writes say so. It
 * exists because the machine that built the app has no emulator: this is the
 * only route to real pixels of the real view hierarchy without hardware.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 33, qualifiers = "w411dp-h891dp-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class ScreenshotTest {

    private static final int WIDTH = 1080;
    private static final int HEIGHT = 1920;

    @Test
    public void renderTheFirstScreen() throws Exception {
        ActivityController<MainActivity> controller =
                Robolectric.buildActivity(MainActivity.class).setup();
        Activity activity = controller.get();
        View decor = activity.getWindow().getDecorView();
        render(decor, "build/screenshots/1-first-run.png", 0);
        render(decor, "build/screenshots/2-scrolled.png", 1500);
    }

    private void render(View decor, String path, int scrollY) throws Exception {
        decor.measure(
                View.MeasureSpec.makeMeasureSpec(WIDTH, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(HEIGHT, View.MeasureSpec.EXACTLY));
        decor.layout(0, 0, WIDTH, HEIGHT);
        if (scrollY > 0) {
            View content = decor.findViewById(android.R.id.content);
            if (content instanceof android.view.ViewGroup) {
                View first = ((android.view.ViewGroup) content).getChildAt(0);
                if (first instanceof android.widget.ScrollView) {
                    ((android.widget.ScrollView) first).scrollTo(0, scrollY);
                }
            }
        }
        Bitmap bitmap = Bitmap.createBitmap(WIDTH, HEIGHT, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(bitmap);
        decor.draw(canvas);
        File file = new File(path);
        File parent = file.getParentFile();
        if (parent != null) {
            parent.mkdirs();
        }
        try (FileOutputStream out = new FileOutputStream(file)) {
            bitmap.compress(Bitmap.CompressFormat.PNG, 100, out);
        }
    }
}
