package app.buddy

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the phone's own AI said is on a plate, as foods and grams (PlateRead): the only thing the server is sent. */
class PlateReadTest {
    @Test
    fun linesBecomeFoodsAndGrams() {
        val got = PlateRead.parse(
            """
            Grilled chicken breast | 120
            - Green salad | about 80 g
            1. Pita bread - 60g
            **Hummus**: 2 tbsp (30 g)
            Rice (1 cup, 150 g) | 150
            grilled chicken breast | 200
            """.trimIndent()
        )
        assertEquals(
            listOf(PlateFood("grilled chicken breast", 120), PlateFood("green salad", 80), PlateFood("pita bread", 60),
                PlateFood("hummus", 30), PlateFood("rice", 150)),
            got,
        )
    }

    @Test
    fun noFoodNoGramsAndLimits() {
        assertTrue(PlateRead.parse("none").isEmpty())
        assertEquals(listOf(PlateFood("tzatziki", 0)), PlateRead.parse("Foods:\nTzatziki"))
        assertEquals(listOf(PlateFood("steak", 250)), PlateRead.parse("Steak\t250 g"))
        assertEquals(113, PlateRead.grams("4 oz"))
        assertEquals(150, PlateRead.grams("1 cup (150 g)"))
        assertEquals(1500, PlateRead.grams("3000 g"))
        assertEquals(0, PlateRead.grams("2"))
        assertEquals(8, PlateRead.parse((1..12).joinToString("\n") { "food item $it | 50" }).size)
        assertTrue(PlateRead.parse("<script>alert(1)</script> | 50").first().name.none { it == '<' })
    }

    @Test
    fun joinedForTheHealthPage() {
        assertEquals("a b c:10|pita bread:60", PlateRead.join(listOf(PlateFood("a:b|c", 10), PlateFood("pita bread", 60))))
    }
}
