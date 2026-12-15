package com.fedrikoshops.app;

import android.content.ClipData;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@CapacitorPlugin(name = "ApkUpdater")
public class ApkUpdaterPlugin extends Plugin {

    private static final int BUFFER_SIZE = 32 * 1024;
    private static final long MAX_APK_BYTES = 250L * 1024L * 1024L;
    private static final String PREFS_NAME = "fedriko_apk_updater";
    private static final String PENDING_APK_PATH = "pending_apk_path";
    private static final String AWAITING_INSTALL_PERMISSION = "awaiting_install_permission";

    private final ExecutorService downloadExecutor = Executors.newSingleThreadExecutor();
    private volatile boolean downloadInProgress = false;
    private long lastProgressAt = 0;
    private File pendingApk;
    private boolean awaitingInstallPermission = false;

    @Override
    public void load() {
        SharedPreferences preferences = getContext().getSharedPreferences(PREFS_NAME, 0);
        String path = preferences.getString(PENDING_APK_PATH, "");
        if (!path.isEmpty()) {
            File candidate = new File(path);
            if (candidate.isFile()) pendingApk = candidate;
        }
        awaitingInstallPermission = preferences.getBoolean(AWAITING_INSTALL_PERMISSION, false);
    }

    @PluginMethod
    public void getAppVersion(PluginCall call) {
        try {
            PackageInfo info;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                info = getContext().getPackageManager().getPackageInfo(getContext().getPackageName(), android.content.pm.PackageManager.PackageInfoFlags.of(0));
            } else {
                //noinspection deprecation
                info = getContext().getPackageManager().getPackageInfo(getContext().getPackageName(), 0);
            }
            JSObject result = new JSObject();
            result.put("versionName", info.versionName == null ? "0.0.0" : info.versionName);
            result.put("versionCode", Build.VERSION.SDK_INT >= Build.VERSION_CODES.P ? info.getLongVersionCode() : info.versionCode);
            call.resolve(result);
        } catch (Exception error) {
            call.reject("Не удалось определить версию приложения.", error);
        }
    }

    @PluginMethod
    public void downloadAndInstall(PluginCall call) {
        String rawUrl = call.getString("url", "").trim();
        if (!isSafeHttpsUrl(rawUrl)) {
            call.reject("Ссылка на APK должна использовать HTTPS.");
            return;
        }
        synchronized (this) {
            if (downloadInProgress) {
                call.reject("Загрузка обновления уже выполняется.");
                return;
            }
            downloadInProgress = true;
            lastProgressAt = 0;
        }

        downloadExecutor.execute(() -> {
            File temporary = null;
            HttpURLConnection connection = null;
            try {
                File downloadDirectory = new File(getContext().getCacheDir(), "apk-updates");
                if (!downloadDirectory.exists() && !downloadDirectory.mkdirs()) {
                    throw new IOException("Не удалось подготовить папку для обновления.");
                }
                temporary = new File(downloadDirectory, "fedriko-update.apk.part");
                File destination = new File(downloadDirectory, "fedriko-update.apk");
                if (temporary.exists() && !temporary.delete()) throw new IOException("Не удалось очистить незавершённую загрузку.");

                connection = openHttpsConnection(new URL(rawUrl));
                long totalBytes = connection.getContentLengthLong();
                if (totalBytes > MAX_APK_BYTES) throw new IOException("Размер APK превышает допустимые 250 МБ.");
                long downloadedBytes = 0;
                byte[] buffer = new byte[BUFFER_SIZE];
                try (InputStream input = new BufferedInputStream(connection.getInputStream());
                     BufferedOutputStream output = new BufferedOutputStream(new FileOutputStream(temporary))) {
                    int read;
                    while ((read = input.read(buffer)) != -1) {
                        downloadedBytes += read;
                        if (downloadedBytes > MAX_APK_BYTES) throw new IOException("Размер APK превышает допустимые 250 МБ.");
                        output.write(buffer, 0, read);
                        if (totalBytes > 0 && downloadedBytes > totalBytes) throw new IOException("Размер загруженного файла не совпадает с ответом сервера.");
                        publishDownloadProgress(downloadedBytes, totalBytes);
                    }
                }
                if (downloadedBytes < 4 || !hasZipSignature(temporary)) throw new IOException("Загруженный файл не похож на APK. Проверьте прямую ссылку.");
                if (totalBytes > 0 && downloadedBytes != totalBytes) throw new IOException("Загрузка APK завершилась не полностью.");
                if (destination.exists() && !destination.delete()) throw new IOException("Не удалось заменить предыдущую загрузку.");
                if (!temporary.renameTo(destination)) throw new IOException("Не удалось сохранить загруженный APK.");
                pendingApk = destination;
                savePendingApk(destination, false);
                publishDownloadProgress(downloadedBytes, totalBytes > 0 ? totalBytes : downloadedBytes);
                runOnUiThread(() -> finishDownloadAndInstall(call));
            } catch (Exception error) {
                if (temporary != null && temporary.exists()) temporary.delete();
                runOnUiThread(() -> {
                    JSObject payload = new JSObject();
                    payload.put("message", safeErrorMessage(error));
                    notifyListeners("downloadFailed", payload);
                    call.reject(safeErrorMessage(error), error);
                });
            } finally {
                if (connection != null) connection.disconnect();
                synchronized (ApkUpdaterPlugin.this) {
                    downloadInProgress = false;
                }
            }
        });
    }

    @PluginMethod
    public void installPending(PluginCall call) {
        File file = pendingApk;
        if (file == null || !file.isFile()) {
            call.reject("Сначала загрузите APK обновления.");
            return;
        }
        if (!canInstallPackages()) {
            awaitingInstallPermission = true;
            savePendingApk(file, true);
            openInstallPermissionSettings();
            JSObject result = new JSObject();
            result.put("permissionRequired", true);
            call.resolve(result);
            return;
        }
        try {
            launchInstaller(file);
            call.resolve(new JSObject().put("installing", true));
        } catch (Exception error) {
            call.reject("Не удалось открыть системный установщик Android.", error);
        }
    }

    @Override
    protected void handleOnResume() {
        if (!awaitingInstallPermission || pendingApk == null || !pendingApk.isFile()) return;
        if (!canInstallPackages()) {
            awaitingInstallPermission = false;
            savePendingApk(pendingApk, false);
            JSObject result = new JSObject();
            result.put("message", "Разрешение на установку приложений не выдано.");
            notifyListeners("installPermissionDenied", result);
            return;
        }
        awaitingInstallPermission = false;
        savePendingApk(pendingApk, false);
        try {
            launchInstaller(pendingApk);
        } catch (Exception error) {
            JSObject result = new JSObject();
            result.put("message", safeErrorMessage(error));
            notifyListeners("installFailed", result);
        }
    }

    @Override
    protected void handleOnDestroy() {
        downloadExecutor.shutdownNow();
    }

    private void finishDownloadAndInstall(PluginCall call) {
        JSObject result = new JSObject();
        result.put("downloaded", true);
        result.put("fileName", "FedrikoShops-update.apk");
        if (!canInstallPackages()) {
            awaitingInstallPermission = true;
            savePendingApk(pendingApk, true);
            result.put("permissionRequired", true);
            call.resolve(result);
            JSObject permissionEvent = new JSObject();
            permissionEvent.put("packageName", getContext().getPackageName());
            notifyListeners("installPermissionRequired", permissionEvent);
            openInstallPermissionSettings();
            return;
        }
        try {
            result.put("installing", true);
            call.resolve(result);
            launchInstaller(pendingApk);
        } catch (Exception error) {
            JSObject event = new JSObject();
            event.put("message", safeErrorMessage(error));
            notifyListeners("installFailed", event);
        }
    }

    private void publishDownloadProgress(long downloadedBytes, long totalBytes) {
        int percent = totalBytes > 0 ? Math.max(0, Math.min(100, (int) Math.floor((downloadedBytes * 100.0d) / totalBytes))) : -1;
        long now = System.currentTimeMillis();
        if (percent < 0) {
            if (downloadedBytes > 0 && now - lastProgressAt < 250) return;
        } else if (percent != 100 && now - lastProgressAt < 100) {
            return;
        }
        lastProgressAt = now;
        JSObject progress = new JSObject();
        progress.put("downloadedBytes", downloadedBytes);
        progress.put("totalBytes", totalBytes);
        progress.put("percent", percent);
        android.app.Activity activity = getActivity();
        if (activity != null) activity.runOnUiThread(() -> notifyListeners("downloadProgress", progress));
    }

    private HttpURLConnection openHttpsConnection(URL firstUrl) throws IOException {
        URL url = firstUrl;
        for (int redirects = 0; redirects <= 5; redirects++) {
            if (!"https".equalsIgnoreCase(url.getProtocol())) throw new IOException("Сервер перенаправил загрузку на небезопасный HTTP-адрес.");
            HttpURLConnection connection = (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(20_000);
            connection.setReadTimeout(30_000);
            connection.setRequestMethod("GET");
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Accept", "application/vnd.android.package-archive, application/octet-stream;q=0.9, */*;q=0.8");
            connection.setRequestProperty("User-Agent", "FedrikoShops-Android-Updater/1.0");
            int status = connection.getResponseCode();
            if (status >= 200 && status < 300) return connection;
            if (status >= 300 && status < 400) {
                String redirect = connection.getHeaderField("Location");
                connection.disconnect();
                if (redirect == null || redirects == 5) throw new IOException("Слишком много перенаправлений при загрузке APK.");
                url = new URL(url, redirect);
                continue;
            }
            connection.disconnect();
            throw new IOException("Сервер не смог выдать APK (HTTP " + status + ").");
        }
        throw new IOException("Не удалось загрузить APK по указанной ссылке.");
    }

    private boolean isSafeHttpsUrl(String value) {
        try {
            URL url = new URL(value);
            return "https".equalsIgnoreCase(url.getProtocol()) && url.getHost() != null && !url.getHost().isEmpty();
        } catch (Exception ignored) {
            return false;
        }
    }

    private boolean hasZipSignature(File file) throws IOException {
        byte[] signature = new byte[4];
        try (InputStream input = new BufferedInputStream(new java.io.FileInputStream(file))) {
            return input.read(signature) == 4 && signature[0] == 'P' && signature[1] == 'K'
                && (signature[2] == 3 || signature[2] == 5 || signature[2] == 7)
                && (signature[3] == 4 || signature[3] == 6 || signature[3] == 8);
        }
    }

    private boolean canInstallPackages() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.O || getContext().getPackageManager().canRequestPackageInstalls();
    }

    private void openInstallPermissionSettings() {
        try {
            Intent intent = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + getContext().getPackageName()));
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getActivity().startActivity(intent);
        } catch (Exception error) {
            JSObject result = new JSObject();
            result.put("message", "Откройте настройки Android и разрешите установку неизвестных приложений для Fedriko Shops.");
            notifyListeners("installFailed", result);
        }
    }

    private void launchInstaller(File file) throws Exception {
        if (file == null || !file.isFile()) throw new IOException("Файл APK не найден.");
        Uri apkUri = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".fileprovider", file);
        Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(apkUri, "application/vnd.android.package-archive");
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        intent.setClipData(ClipData.newUri(getContext().getContentResolver(), "Fedriko Shops APK update", apkUri));
        getActivity().startActivity(intent);
        pendingApk = null;
        awaitingInstallPermission = false;
        clearPendingApk();
        notifyListeners("installStarted", new JSObject());
    }

    private void savePendingApk(File file, boolean awaitingPermission) {
        SharedPreferences preferences = getContext().getSharedPreferences(PREFS_NAME, 0);
        preferences.edit()
            .putString(PENDING_APK_PATH, file == null ? "" : file.getAbsolutePath())
            .putBoolean(AWAITING_INSTALL_PERMISSION, awaitingPermission)
            .apply();
    }

    private void clearPendingApk() {
        getContext().getSharedPreferences(PREFS_NAME, 0).edit()
            .remove(PENDING_APK_PATH)
            .putBoolean(AWAITING_INSTALL_PERMISSION, false)
            .apply();
    }

    private void runOnUiThread(Runnable action) {
        if (getActivity() == null) return;
        getActivity().runOnUiThread(action);
    }

    private String safeErrorMessage(Exception error) {
        String message = error == null ? "Неизвестная ошибка загрузки." : error.getMessage();
        return message == null || message.trim().isEmpty() ? "Не удалось загрузить или установить обновление." : message;
    }
}
