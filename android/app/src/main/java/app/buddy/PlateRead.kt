package app.buddy

/**
 * What the phone's own AI (Gemini Nano, PlateAI.kt) said is on the plate, as foods and its guess of the grams: one
 * "food | grams" line each. Only these names and numbers go to the owner's server (Health → Food → Your plate), where
 * USDA's numbers and the verdict are worked out by code; the picture never leaves the phone. Plain Kotlin, no Android.
 */
data class PlateFood(val name: String, val grams: Int)

object PlateRead {
    const val MAX = 8

    /** The question asked with the photo: names a nutrition list knows, and grams, one food a line. */
    const val PROMPT = "List each food on this plate or in this bowl, one per line, as: food name | grams. " +
        "Use plain names a nutrition database would use, such as grilled chicken breast | 120, green salad | 80, " +
        "pita bread | 60, white rice | 150. Estimate the grams from what you see. Name sauces and dressings you can " +
        "see as their own line. No other words. If there is no food, answer: none"

    private val number = Regex("""(\d+(?:[.,]\d+)?)\s*(kg|g|gram|grams|gm|oz|ounce|ounces|ml)?\b""", RegexOption.IGNORE_CASE)
    private val bullet = Regex("""^\s*(?:[-*•·]+|\d+[.)])\s*""")
    private val notName = Regex("""[^\p{L}\p{N} '&(),.-]""")

    /** The foods in the AI's answer: at most [MAX], each named once, grams between 5 and 1,500 (0 when it gave none). */
    fun parse(answer: String): List<PlateFood> {
        val out = LinkedHashMap<String, PlateFood>()
        for (raw in answer.lines()) {
            val line = raw.replace(bullet, "").replace("**", "").trim()
            if (line.isEmpty() || line.equals("none", ignoreCase = true) || line.endsWith(":")) continue
            val cut = line.indexOfFirst { it == '|' || it == '\t' }.let { if (it >= 0) it else line.indexOf(" - ") }
            val (namePart, amountPart) = if (cut >= 0) line.substring(0, cut) to line.substring(cut + 1)
                else line.indexOf(':').let { c -> if (c > 0) line.substring(0, c) to line.substring(c + 1) else line to "" }
            val name = clean(if (amountPart.isEmpty()) namePart.replace(number, " ") else namePart)
            if (name.length < 2 || name.equals("none", ignoreCase = true) || name.equals("food", ignoreCase = true)) continue
            val key = name.lowercase()
            if (key !in out && out.size < MAX) out[key] = PlateFood(name, grams(amountPart.ifEmpty { line }))
        }
        return out.values.toList()
    }

    /** The grams in "about 120 g", "120g", "1 cup (150 g)", "4 oz": a weight in grams first, else ounces, else a bare number. */
    fun grams(text: String): Int {
        val found = number.findAll(text).map { m ->
            val v = m.groupValues[1].replace(',', '.').toDoubleOrNull() ?: 0.0
            when (m.groupValues[2].lowercase()) {
                "g", "gram", "grams", "gm", "ml" -> v to 0
                "kg" -> v * 1000 to 0
                "oz", "ounce", "ounces" -> v * 28.35 to 1
                else -> v to 2
            }
        }.sortedBy { it.second }.firstOrNull() ?: return 0
        val g = found.first.toInt()
        return if (g in 5..1500) g else if (g > 1500) 1500 else 0
    }

    private fun clean(s: String): String =
        s.replace(Regex("""\(.*?\)"""), " ").replace(notName, " ").split(Regex("\\s+")).filter { it.isNotBlank() }.joinToString(" ")
            .trim(' ', '.', ',', '-').take(60).replaceFirstChar { it.lowercase() }

    /** For the Health page's address: "grilled chicken breast:120|green salad:80" (names have no ':' or '|'). */
    fun join(foods: List<PlateFood>): String =
        foods.take(MAX).joinToString("|") { "${it.name.replace(Regex("[:|]"), " ")}:${it.grams}" }
}
