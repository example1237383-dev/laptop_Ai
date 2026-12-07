# JARVIS companion — ProGuard/R8 rules.
#
# The debug APK does not run R8, but the release build type references this file,
# so it must exist for the build to configure. Keep the rules conservative: the
# app uses reflection-free Kotlin, but OkHttp and the bundled ZXing scanner rely
# on optional platform classes that R8 would otherwise warn about.

# OkHttp: suppress warnings about optional Conscrypt/BouncyCastle providers.
-dontwarn okhttp3.**
-dontwarn okio.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**

# ZXing embedded scanner is referenced by name from the manifest.
-keep class com.journeyapps.barcodescanner.** { *; }
-keep class com.google.zxing.** { *; }

# Kotlin metadata used by reflection in Compose tooling.
-keepattributes RuntimeVisibleAnnotations,RuntimeVisibleParameterAnnotations
