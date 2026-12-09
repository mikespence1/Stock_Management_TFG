package org.givingflow.mobile;

import android.content.Intent;
import android.os.Bundle;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Toast;

import androidx.activity.ComponentActivity;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.ImageCapture;
import androidx.camera.core.ImageCaptureException;
import androidx.camera.core.Preview;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.core.content.ContextCompat;

import java.io.File;
import java.util.concurrent.Executor;

public final class ItemCameraActivity extends ComponentActivity {
    static final String OUTPUT_PATH = "outputPath";
    static final String ERROR = "cameraError";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        String outputPath = getIntent().getStringExtra(OUTPUT_PATH);
        if (outputPath == null) {
            finishWithError("Could not prepare the item photo.");
            return;
        }
        File output = new File(outputPath);
        Executor main = ContextCompat.getMainExecutor(this);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(
                    WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        PreviewView viewfinder = new PreviewView(this);
        root.addView(viewfinder, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout actions = new LinearLayout(this);
        Button cancel = new Button(this);
        cancel.setText("Cancel");
        cancel.setOnClickListener(view -> finish());
        Button takePhoto = new Button(this);
        takePhoto.setText("Take photo");
        takePhoto.setEnabled(false);
        actions.addView(cancel, new LinearLayout.LayoutParams(0, -2, 1));
        actions.addView(takePhoto, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(actions);
        setContentView(root);

        var providerFuture = ProcessCameraProvider.getInstance(this);
        providerFuture.addListener(() -> {
            if (isFinishing() || isDestroyed()) return;
            try {
                ProcessCameraProvider provider = providerFuture.get();
                CameraSelector camera = provider.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA)
                    ? CameraSelector.DEFAULT_BACK_CAMERA : CameraSelector.DEFAULT_FRONT_CAMERA;
                Preview preview = new Preview.Builder().build();
                preview.setSurfaceProvider(viewfinder.getSurfaceProvider());
                ImageCapture capture = new ImageCapture.Builder().build();
                provider.bindToLifecycle(this, camera, preview, capture);
                takePhoto.setOnClickListener(view -> {
                    takePhoto.setEnabled(false);
                    cancel.setEnabled(false);
                    capture.setTargetRotation(viewfinder.getDisplay().getRotation());
                    capture.takePicture(new ImageCapture.OutputFileOptions.Builder(output).build(),
                        main, new ImageCapture.OnImageSavedCallback() {
                            @Override
                            public void onImageSaved(ImageCapture.OutputFileResults result) {
                                setResult(RESULT_OK);
                                finish();
                            }

                            @Override
                            public void onError(ImageCaptureException error) {
                                Toast.makeText(ItemCameraActivity.this, "Could not take the photo. Try again.",
                                    Toast.LENGTH_SHORT).show();
                                takePhoto.setEnabled(true);
                                cancel.setEnabled(true);
                            }
                        });
                });
                takePhoto.setEnabled(true);
            } catch (Exception error) {
                finishWithError("Could not open the device camera. Use Library to select an item photo.");
            }
        }, main);
    }

    private void finishWithError(String message) {
        setResult(RESULT_CANCELED, new Intent().putExtra(ERROR, message));
        finish();
    }
}
