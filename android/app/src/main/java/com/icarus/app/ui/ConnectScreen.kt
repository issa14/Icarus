package com.icarus.app.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.icarus.app.R
import com.icarus.app.ServerUrl

/** N'affiche que le jeton, prêt à copier.  Chemins de l'installation Termux + Debian. */
private const val TOKEN_COMMAND =
    "proot-distro login debian -- sed -n 's/^ICARUS_API_TOKEN=//p' /root/icarus/.env"

@Composable
fun ConnectScreen(suggestedUrl: String, connecting: Boolean, connect: (String, String) -> Unit) {
    var url by rememberSaveable { mutableStateOf(suggestedUrl) }
    var token by remember { mutableStateOf("") } // jamais écrit dans l'état sauvegardé
    var showToken by remember { mutableStateOf(false) }
    val fieldColors = OutlinedTextFieldDefaults.colors(
        focusedBorderColor = Sun,
        unfocusedBorderColor = Line,
        focusedLabelColor = Sun,
        unfocusedLabelColor = Muted,
        cursorColor = Sun,
        focusedTextColor = Fg,
        unfocusedTextColor = Fg,
        focusedContainerColor = Ink,
        unfocusedContainerColor = Ink,
    )

    Column(
        Modifier
            .fillMaxSize()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 32.dp),
        verticalArrangement = Arrangement.spacedBy(24.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Image(
                painter = painterResource(R.drawable.ic_mark),
                contentDescription = "Icarus",
                modifier = Modifier.size(72.dp),
            )
            Text("Icarus", style = MaterialTheme.typography.headlineMedium, color = Fg)
            Text(
                "Pilotez votre bot de portefeuille.\nVos clés Binance restent sur votre serveur.",
                color = Muted,
                style = MaterialTheme.typography.bodyMedium,
                textAlign = TextAlign.Center,
            )
        }

        Column(
            Modifier.fillMaxWidth().icarusCard().padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            OutlinedTextField(
                value = url,
                onValueChange = { url = it },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                shape = ButtonShape,
                colors = fieldColors,
                label = { Text("Adresse du serveur") },
                placeholder = { Text("https://bot.exemple.com", color = Muted.copy(alpha = 0.6f)) },
                keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Uri),
            )
            val local = ServerUrl.isLocal(url.trim())
            if (!local) {
                TextButton(onClick = { url = ServerUrl.LOCAL }) {
                    Text("Le bot tourne sur ce téléphone", color = Sun)
                }
            }
            OutlinedTextField(
                value = token,
                onValueChange = { token = it },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                shape = ButtonShape,
                colors = fieldColors,
                label = { Text("Jeton d'accès") },
                supportingText = { Text("Valeur de ICARUS_API_TOKEN sur le serveur", color = Muted) },
                visualTransformation = if (showToken) VisualTransformation.None else PasswordVisualTransformation(),
                trailingIcon = {
                    TextButton(onClick = { showToken = !showToken }) {
                        Text(if (showToken) "Masquer" else "Voir", color = Muted)
                    }
                },
                keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Password),
            )
            if (local) TokenHelp()
            Spacer(Modifier.height(4.dp))
            Button(
                onClick = { connect(url, token) },
                modifier = Modifier.fillMaxWidth().height(52.dp),
                enabled = !connecting && url.isNotBlank() && token.isNotBlank(),
                shape = ButtonShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = Sun,
                    contentColor = Ink,
                    disabledContainerColor = Line,
                    disabledContentColor = Muted,
                ),
            ) {
                if (connecting) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CircularProgressIndicator(
                            color = Muted,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(16.dp),
                        )
                        Text("Connexion…")
                    }
                } else {
                    Text("Se connecter")
                }
            }
        }
    }
}

/** Où trouver le jeton quand le bot tourne dans Termux, sur ce même téléphone. */
@Composable
private fun TokenHelp() {
    val clipboard = LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }
    Column(
        Modifier.fillMaxWidth().icarusCard(background = Ink, shape = ButtonShape).padding(12.dp),
        Arrangement.spacedBy(8.dp),
    ) {
        Text(
            "Pour retrouver le jeton, collez cette commande dans Termux, puis copiez la ligne affichée :",
            color = Muted,
            style = MaterialTheme.typography.bodySmall,
        )
        SelectionContainer {
            Text(TOKEN_COMMAND, color = Fg, style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace)
        }
        TextButton(
            onClick = {
                clipboard.setText(AnnotatedString(TOKEN_COMMAND))
                copied = true
            },
            modifier = Modifier.align(Alignment.End),
        ) { Text(if (copied) "Commande copiée" else "Copier la commande", color = Sun) }
    }
}

/** Rien du compte n'est composé derrière cet écran. */
@Composable
fun LockScreen(unlock: () -> Unit) = Column(
    Modifier.fillMaxSize().padding(32.dp),
    Arrangement.spacedBy(20.dp, Alignment.CenterVertically),
    Alignment.CenterHorizontally,
) {
    Image(painterResource(R.drawable.ic_mark), contentDescription = null, modifier = Modifier.size(72.dp))
    Text("Icarus est verrouillé", style = MaterialTheme.typography.titleLarge, color = Fg)
    Button(
        onClick = unlock,
        modifier = Modifier.height(48.dp),
        shape = ButtonShape,
        colors = ButtonDefaults.buttonColors(containerColor = Sun, contentColor = Ink),
    ) { Text("Déverrouiller") }
}
