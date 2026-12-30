package com.icarus.app

import android.Manifest
import android.app.KeyguardManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.icarus.app.ui.BotScreen
import com.icarus.app.ui.ButtonShape
import com.icarus.app.ui.ConnectScreen
import com.icarus.app.ui.Fg
import com.icarus.app.ui.IcarusTheme
import com.icarus.app.ui.Ink
import com.icarus.app.ui.JournalScreen
import com.icarus.app.ui.LockScreen
import com.icarus.app.ui.Line
import com.icarus.app.ui.Muted
import com.icarus.app.ui.NavIcons
import com.icarus.app.ui.Panel
import com.icarus.app.ui.PanelRaised
import com.icarus.app.ui.PerformanceScreen
import com.icarus.app.ui.SettingsScreen
import com.icarus.app.ui.Sun
import com.icarus.app.ui.SunSoft

class MainActivity : ComponentActivity() {
    private val model: MainViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val dark = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
        enableEdgeToEdge(dark, dark)
        setContent {
            IcarusTheme {
                val state by model.state.collectAsStateWithLifecycle()
                val snackbar = remember { SnackbarHostState() }
                val owner = LocalLifecycleOwner.current
                LaunchedEffect(owner) {
                    owner.repeatOnLifecycle(Lifecycle.State.STARTED) { model.stream() }
                }
                LaunchedEffect(state.lock) {
                    // Masque l'aperçu des apps récentes et interdit les captures.
                    if (state.lock) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                }
                if (state.locked) {
                    val prompt = rememberLauncherForActivityResult(
                        ActivityResultContracts.StartActivityForResult(),
                    ) { if (it.resultCode == RESULT_OK) model.unlocked() }
                    val unlock = {
                        val intent = credentialIntent()
                        // Plus aucun code sur le téléphone : rien à demander.
                        if (intent == null) model.unlocked() else prompt.launch(intent)
                    }
                    LaunchedEffect(Unit) { unlock() }
                    Surface(color = Ink) { LockScreen(unlock) }
                    return@IcarusTheme
                }
                LaunchedEffect(state.message) {
                    state.message?.let {
                        snackbar.showSnackbar(it)
                        model.messageShown()
                    }
                }
                val server = state.server
                if (server != null && Build.VERSION.SDK_INT >= 33) {
                    val ask = rememberLauncherForActivityResult(
                        ActivityResultContracts.RequestPermission(),
                    ) {}
                    LaunchedEffect(Unit) { ask.launch(Manifest.permission.POST_NOTIFICATIONS) }
                }

                var tab by rememberSaveable { mutableIntStateOf(0) }
                val items = remember {
                    listOf(
                        "Bot" to NavIcons.Bot,
                        "Performance" to NavIcons.Performance,
                        "Journal" to NavIcons.Journal,
                        "Réglages" to NavIcons.Settings,
                    )
                }
                val saved = rememberSaveableStateHolder()
                BackHandler(server != null && tab != 0) { tab = 0 }
                Scaffold(
                    containerColor = Ink,
                    snackbarHost = {
                        SnackbarHost(snackbar) { data ->
                            Snackbar(
                                snackbarData = data,
                                containerColor = PanelRaised,
                                contentColor = Fg,
                                shape = ButtonShape,
                            )
                        }
                    },
                    bottomBar = {
                        if (server != null) {
                            Column {
                                HorizontalDivider(thickness = 1.dp, color = Line)
                                NavigationBar(
                                    containerColor = Panel,
                                    tonalElevation = 0.dp,
                                    modifier = Modifier.navigationBarsPadding(),
                                ) {
                                    items.forEachIndexed { i, (label, icon) ->
                                        NavigationBarItem(
                                            selected = tab == i,
                                            onClick = { tab = i },
                                            icon = {
                                                Icon(
                                                    imageVector = icon,
                                                    contentDescription = label,
                                                    modifier = Modifier.size(22.dp),
                                                )
                                            },
                                            label = { Text(label) },
                                            colors = NavigationBarItemDefaults.colors(
                                                selectedIconColor = Sun,
                                                selectedTextColor = Sun,
                                                indicatorColor = SunSoft,
                                                unselectedIconColor = Muted,
                                                unselectedTextColor = Muted,
                                                disabledIconColor = Color.Transparent,
                                            ),
                                        )
                                    }
                                }
                            }
                        }
                    },
                ) { insets ->
                    Box(Modifier.fillMaxSize().padding(insets)) {
                        if (server == null) {
                            ConnectScreen(state.suggestedUrl, state.connecting, model::connect)
                        } else {
                            AnimatedContent(
                                targetState = tab,
                                transitionSpec = {
                                    fadeIn(tween(180)) togetherWith fadeOut(tween(120))
                                },
                                label = "tabTransition",
                            ) { currentTab ->
                                // Garde le défilement et les filtres d'un onglet à l'autre.
                                saved.SaveableStateProvider(currentTab) {
                                    when (currentTab) {
                                        0 -> BotScreen(state, model::control, model::setEquityDays, model::openSymbol)
                                        1 -> PerformanceScreen(state)
                                        2 -> JournalScreen(state, model::loadMore, model::exportFills)
                                        else -> SettingsScreen(server, state, model::setAlerts, ::setLock) {
                                            tab = 0
                                            model.disconnect()
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        model.shown()
    }

    override fun onStop() {
        super.onStop()
        model.hidden()
    }

    private fun setLock(on: Boolean) {
        if (on && credentialIntent() == null) model.say("Définissez d'abord un code de verrouillage sur le téléphone")
        else model.setLock(on)
    }

    /** Écran d'Android qui demande empreinte, schéma ou code ; nul si le téléphone n'en a pas. */
    @Suppress("DEPRECATION") // BiometricPrompt exigerait une dépendance et l'API 30 pour le même écran
    private fun credentialIntent(): Intent? = getSystemService(KeyguardManager::class.java)
        .createConfirmDeviceCredentialIntent("Icarus", "Confirmez que c'est bien vous")
}
