# Flutter/R8: dvigatel va plagin sinflari reflection orqali chaqiriladi — saqlanadi.
-keep class io.flutter.** { *; }
-keep class io.flutter.plugins.** { *; }
-dontwarn io.flutter.embedding.**

# WebView JavaScript interfeysi (agar qo'shilsa) va AndroidX WebKit
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
