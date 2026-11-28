plugins {
    id("com.android.application") version "8.7.3" apply false
    // Kotlin 2.2: ML Kit's Prompt API (the phone's own AI, PlateAI.kt) is built with it, and 2.0 can't read it
    id("org.jetbrains.kotlin.android") version "2.2.20" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.2.20" apply false
}
