package com.icarus.app

import com.icarus.app.ui.Fmt
import com.icarus.app.ui.modeColors
import java.time.ZoneOffset
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LogicTest {
    private fun event(id: Long, level: String, message: String = "m$id") = Event(id, 0.0, level, message)
    private fun status(daily: Double, state: String = "running") =
        Status(state, dailyPnlPct = daily, limits = Limits(5.0, 15.0))

    @Test fun uneAlerteCritiqueNeSeCachePas() {
        val alerts = Alerts.forEvents(listOf(event(3, "warning"), event(2, "critical"), event(1, "info")), AlertPrefs())
        assertEquals("Alerte critique (+1)", alerts.single().title)
        assertEquals("m2", alerts.single().text)
    }

    @Test fun lesPreferencesSontRespectees() {
        val events = listOf(event(2, "info", "Rebalancement 30/12"), event(1, "critical"))
        assertTrue(Alerts.forEvents(events, AlertPrefs(serious = false)).isEmpty())
        val quiet = Alerts.forEvents(events, AlertPrefs(serious = false, rebalance = true)).single()
        assertFalse(quiet.urgent)
    }

    @Test fun laLimitePrevientUneSeuleFois() {
        val (first, warned) = Alerts.forLimits(status(-3.6), false, AlertPrefs())
        assertEquals(Alerts.LIMIT, first?.id)
        assertNull(Alerts.forLimits(status(-3.9), warned, AlertPrefs()).first)
        assertTrue("oscille autour du seuil", Alerts.forLimits(status(-3.0), warned, AlertPrefs()).second)
        assertFalse("réarmée", Alerts.forLimits(status(-1.0), warned, AlertPrefs()).second)
        assertNull(Alerts.forLimits(status(-6.0, "halted"), false, AlertPrefs()).first)
    }

    @Test fun lesPagesDejaChargeesSontGardees() {
        assertEquals(listOf(5L, 4L, 3L, 2L), mergeHistory(listOf(5L, 4L, 3L), listOf(4L, 3L, 2L)) { it })
        assertEquals("un trou : on repart de zéro", listOf(9L, 8L), mergeHistory(listOf(9L, 8L), listOf(3L, 2L)) { it })
        assertEquals(emptyList<Long>(), mergeHistory(emptyList<Long>(), listOf(1L)) { it })
    }

    @Test fun csvLisibleParUnTableurFrancais() {
        val fill = Fill(7, 0.0, "BTCUSDT", "sell", 0.001, 95000.5, 1.0E-5, -0.25, "a;b")
        val lines = fillsToCsv(listOf(fill), ZoneOffset.UTC).split("\r\n")
        assertEquals("7;1970-01-01 00:00:00;BTCUSDT;vente;0,001;95000,5;0,00001;-0,25;\"a;b\"", lines[1])
    }

    /** Le serveur dit « réel », pas « real » : le compte réel doit sauter aux yeux. */
    @Test fun leCompteReelEstDistingue() = assertNotEquals(modeColors("papier"), modeColors("réel"))

    @Test fun durees() {
        assertEquals("5 min", Fmt.duration(300.0))
        assertEquals("2 h 05", Fmt.duration(7500.0))
        assertEquals("1 j 1 h", Fmt.duration(90_000.0))
    }

    @Test fun unMontantNulNaPasDeSigne() {
        assertEquals("0,00 %", Fmt.signedPct(-0.004))
        assertEquals("+0,01 %", Fmt.signedPct(0.01))
        assertEquals("−1,50 %", Fmt.signedPct(-1.5))
    }

    @Test fun serveurLocal() {
        assertTrue(ServerUrl.isLocal("http://127.0.0.1:8080"))
        assertFalse(ServerUrl.isLocal("http://192.168.1.10:8080"))
    }
}
