import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

/// Savdoyim brend ranglari — saytдаги (base.html) DARK tema tokenlariga mos.
class AppRang {
  static const bg = Color(0xFF070B14);
  static const bg2 = Color(0xFF0B1220);
  static const bg3 = Color(0xFF101A2D);
  static const card = Color(0xFF111C30);
  static const card2 = Color(0xFF15233C);
  static const border = Color(0xFF233552);
  static const border2 = Color(0xFF304666);

  // Brend ranglari — logotipдан (to'q sariq → binafsha gradient)
  static const accent = Color(0xFF7C3AED);   // binafsha (asosiy)
  static const accent2 = Color(0xFFF26A21);  // to'q sariq (orange)
  static const accent3 = Color(0xFFF7931E);  // yorqin sariq-orange (gradient)

  static const success = Color(0xFF20C997);
  static const warn = Color(0xFFFFB020);
  static const danger = Color(0xFFFF5C5C);

  static const text = Color(0xFFF7FAFF);
  static const text2 = Color(0xFFB3C1D8);
  static const text3 = Color(0xFF7B8CA7);

  // Eski kod bilan moslik uchun taxalluslar
  static const brand = accent;
  static const brand2 = accent2;
  static const qizil = danger;
  static const yashil = success;
  static const sariq = warn;
  static const fon = bg;
}

ThemeData savdoyimTheme() {
  final scheme = const ColorScheme.dark(
    primary: AppRang.accent,
    secondary: AppRang.accent3,
    surface: AppRang.card,
    error: AppRang.danger,
    onPrimary: Colors.white,
    onSurface: AppRang.text,
  );

  final textTheme = GoogleFonts.outfitTextTheme(
    ThemeData(brightness: Brightness.dark).textTheme,
  ).apply(bodyColor: AppRang.text, displayColor: AppRang.text);

  return ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    colorScheme: scheme,
    scaffoldBackgroundColor: AppRang.bg,
    canvasColor: AppRang.bg,
    textTheme: textTheme,
    appBarTheme: AppBarTheme(
      backgroundColor: AppRang.bg2,
      foregroundColor: AppRang.text,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: GoogleFonts.outfit(
          fontSize: 19, fontWeight: FontWeight.w700, color: AppRang.text),
    ),
    cardTheme: CardThemeData(
      elevation: 0,
      color: AppRang.card,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: const BorderSide(color: AppRang.border),
      ),
      margin: EdgeInsets.zero,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: AppRang.bg3,
      isDense: true,
      hintStyle: const TextStyle(color: AppRang.text3),
      labelStyle: const TextStyle(color: AppRang.text2),
      prefixIconColor: AppRang.text3,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: AppRang.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: AppRang.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: AppRang.accent, width: 1.6),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: AppRang.accent,
        foregroundColor: Colors.white,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        padding: const EdgeInsets.symmetric(vertical: 13, horizontal: 18),
        textStyle: GoogleFonts.outfit(fontSize: 15, fontWeight: FontWeight.w600),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: AppRang.bg2,
      indicatorColor: AppRang.accent.withValues(alpha: 0.20),
      iconTheme: WidgetStateProperty.resolveWith((s) => IconThemeData(
          color: s.contains(WidgetState.selected) ? AppRang.accent : AppRang.text3)),
      labelTextStyle: WidgetStateProperty.all(
        GoogleFonts.outfit(fontSize: 12, fontWeight: FontWeight.w600, color: AppRang.text2),
      ),
      height: 64,
    ),
    dividerTheme: const DividerThemeData(color: AppRang.border, thickness: 1),
    listTileTheme: const ListTileThemeData(iconColor: AppRang.text2),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: AppRang.card2,
      contentTextStyle: const TextStyle(color: AppRang.text),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: AppRang.card,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(color: AppRang.accent),
  );
}
