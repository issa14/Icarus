package com.icarus.app

import android.Manifest
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.icarus.app.ui.BotScreen
import com.icarus.app.ui.ConnectScreen
import com.icarus.app.ui.IcarusTheme
import com.icarus.app.ui.JournalScreen
import com.icarus.app.ui.Muted
import com.icarus.app.ui.ServerScreen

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
                Scaffold(
                    snackbarHost = { SnackbarHost(snackbar) },
                    bottomBar = {
                        if (server != null) {
                            TabRow(
                                selectedTabIndex = tab,
                                modifier = Modifier.navigationBarsPadding(),
                            ) {
                                listOf("Bot", "Journal", "Serveur").forEachIndexed { i, name ->
                                    Tab(
                                        tab == i, onClick = { tab = i }, text = { Text(name) },
                                        unselectedContentColor = Muted,
                                    )
                                }
                            }
                        }
                    },
                ) { insets ->
                    Box(Modifier.fillMaxSize().padding(insets)) {
                        when {
                            server == null -> ConnectScreen(state.connecting, model::connect)
                            tab == 0 -> BotScreen(state, model::control, model::setEquityDays)
                            tab == 1 -> JournalScreen(state)
                            else -> ServerScreen(server, state, model::disconnect)
                        }
                    }
                }
            }
        }
    }
}
