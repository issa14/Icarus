package com.icarus.app

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

class ApiTest {
    private val web = MockWebServer()
    private lateinit var api: Api

    @Before fun start() {
        web.start()
        api = Api(Server("http://localhost:${web.port}", "secret"))
    }

    @After fun stop() = web.shutdown()

    private fun reply(code: Int, body: String) = web.enqueue(MockResponse().setResponseCode(code).setBody(body))

    /** Réponse réelle du serveur Python, champs inconnus de l'app compris. */
    @Test fun litLeStatutReel() = runBlocking {
        reply(200, javaClass.getResource("/status.json")!!.readText())
        val s = api.status()
        assertEquals("running", s.state)
        assertEquals(5.0, s.limits.dailyLossPct, 0.0)
        assertTrue(s.equity!! > 0)
        val sent = web.takeRequest()
        assertEquals("Bearer secret", sent.getHeader("Authorization"))
        assertEquals("/api/v1/status", sent.path)
    }

    @Test fun jetonRefuse() = expect(401, "{}", Api.BAD_TOKEN)

    @Test fun erreurDuServeurTransmise() = expect(502, """{"detail":"2 position(s) ouvertes"}""", "2 position(s) ouvertes")

    @Test fun pageQuiNEstPasIcarus() = expect(200, "<html>", "Cette adresse ne répond pas comme un serveur Icarus")

    @Test fun neSuitPasLesRedirections() {
        web.enqueue(MockResponse().setResponseCode(302).setHeader("Location", web.url("/ailleurs")))
        expect(null, "", "Erreur du serveur (302)")
        assertEquals(1, web.requestCount)
    }

    private fun expect(code: Int?, body: String, message: String) = runBlocking {
        if (code != null) reply(code, body)
        try {
            api.status()
            fail("Une erreur était attendue")
        } catch (e: ApiException) {
            assertEquals(message, e.message)
        }
    }
}

class ServerUrlTest {
    private fun ok(input: String) = ServerUrl.parse(input).getOrNull()

    @Test fun accepte() {
        assertEquals("https://bot.exemple.com", ok(" bot.exemple.com/ "))
        assertEquals("http://100.101.1.2:8080", ok("http://100.101.1.2:8080"))
        assertEquals("http://192.168.1.10:8080", ok("http://192.168.1.10:8080/"))
        assertEquals("http://vps.tail1234.ts.net:8080", ok("http://vps.tail1234.ts.net:8080"))
    }

    @Test fun refuseLeClairSurInternet() {
        listOf(
            "http://bot.exemple.com", "http://34.84.10.10:8080", "http://100.128.0.1",
            "http://10.evil.com", "http://192.168.1.10@evil.com", "http://172.32.0.1",
        ).forEach { assertEquals(it, null, ok(it)) }
    }

    @Test fun refuseLeNimporteQuoi() =
        listOf("", "   ", "ftp://x.fr", "https://", "a b").forEach { assertEquals(it, null, ok(it)) }
}
