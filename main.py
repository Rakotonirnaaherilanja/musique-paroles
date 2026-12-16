"""
Musique avec paroles - version Android (Kivy).
Copie un lien YouTube, ouvre l'app, appuie sur Télécharger. C'est tout.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import certifi

os.environ.setdefault("SSL_CERT_FILE", certifi.where())

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import platform

import yt_dlp
from mutagen.mp4 import MP4

LRCLIB = "https://lrclib.net/api"


# ---------- Paroles ----------
def nettoyer(texte: str) -> str:
    texte = re.sub(r"\(.*?\)|\[.*?\]", "", texte)
    texte = re.sub(r"official|officiel|clip|video|vidéo|lyrics|audio|\bhd\b|\b4k\b",
                   "", texte, flags=re.I)
    return re.sub(r"\s+", " ", texte).strip(" -|")


def separer_artiste_titre(info: dict):
    titre = nettoyer(info.get("track") or info.get("title", ""))
    artiste = info.get("artist") or ""
    if not artiste and " - " in titre:
        artiste, titre = [p.strip() for p in titre.split(" - ", 1)]
    if not artiste:
        artiste = nettoyer(info.get("uploader", "")).replace(" - Topic", "")
    return artiste, titre


def appel_api(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "paroles-dl/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError):
        return None


def chercher_paroles(artiste: str, titre: str, duree=None):
    params = {"artist_name": artiste, "track_name": titre}
    if duree:
        params["duration"] = duree
    res = appel_api(f"{LRCLIB}/get?{urllib.parse.urlencode(params)}")
    if res:
        return res
    res = appel_api(f"{LRCLIB}/search?q={urllib.parse.quote(f'{artiste} {titre}')}")
    if res:
        return res[0]
    res = appel_api(f"{LRCLIB}/search?q={urllib.parse.quote(titre)}")
    return res[0] if res else None


def integrer_paroles(chemin: Path, texte: str):
    if chemin.suffix.lower() == ".m4a":
        audio = MP4(chemin)
        audio["\xa9lyr"] = [texte]
        audio.save()


def scanner_media(chemin: Path):
    """Android : fait apparaître la musique dans les lecteurs de musique."""
    try:
        from jnius import autoclass
        activite = autoclass("org.kivy.android.PythonActivity").mActivity
        scanner = autoclass("android.media.MediaScannerConnection")
        scanner.scanFile(activite, [str(chemin)], None, None)
    except Exception:
        pass


# ---------- Application ----------
class MusiqueParoles(App):
    def build(self):
        self.title = "Musique avec paroles"
        Window.softinput_mode = "below_target"

        racine = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))

        racine.add_widget(Label(text="Musique avec paroles", font_size="22sp",
                                size_hint_y=None, height=dp(44)))

        self.champ = TextInput(hint_text="Colle le lien YouTube ici", multiline=False,
                               size_hint_y=None, height=dp(48))
        racine.add_widget(self.champ)

        self.bouton = Button(text="Télécharger", font_size="18sp",
                             size_hint_y=None, height=dp(56))
        self.bouton.bind(on_release=self.lancer)
        racine.add_widget(self.bouton)

        self.barre = ProgressBar(max=100, size_hint_y=None, height=dp(14))
        racine.add_widget(self.barre)

        self.statut = Label(text="Copie un lien YouTube, puis appuie sur Télécharger.",
                            size_hint_y=None, height=dp(60), halign="left")
        self.statut.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        racine.add_widget(self.statut)

        defilement = ScrollView()
        self.paroles = Label(text="", size_hint_y=None, halign="left", valign="top")
        self.paroles.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        self.paroles.bind(texture_size=lambda w, s: setattr(w, "height", s[1]))
        defilement.add_widget(self.paroles)
        racine.add_widget(defilement)

        return racine

    def on_start(self):
        if platform == "android":
            try:
                from android.permissions import Permission, request_permissions
                request_permissions([Permission.WRITE_EXTERNAL_STORAGE,
                                     Permission.READ_EXTERNAL_STORAGE])
            except Exception:
                pass
        self.remplir_depuis_presse_papiers()

    def remplir_depuis_presse_papiers(self):
        try:
            copie = (Clipboard.paste() or "").strip()
            if copie.startswith("http"):
                self.champ.text = copie
        except Exception:
            pass

    # -- utilitaires pour mettre à jour l'écran depuis le thread --
    def ui(self, fonction, *args):
        Clock.schedule_once(lambda dt: fonction(*args), 0)

    def set_statut(self, msg):
        self.ui(setattr, self.statut, "text", msg)

    def set_progres(self, val):
        self.ui(setattr, self.barre, "value", val)

    def set_paroles(self, texte):
        self.ui(setattr, self.paroles, "text", texte)

    def dossier_sortie(self) -> Path:
        if platform == "android":
            try:
                from android.storage import primary_external_storage_path
                d = Path(primary_external_storage_path()) / "Music" / "musique_paroles"
                d.mkdir(parents=True, exist_ok=True)
                test = d / ".test"
                test.write_text("x")
                test.unlink()
                return d
            except Exception:
                pass
            d = Path(self.user_data_dir) / "musique"
        else:
            d = Path.home() / "musique_paroles"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def lancer(self, *_):
        url = self.champ.text.strip()
        if not url.startswith("http"):
            self.remplir_depuis_presse_papiers()
            url = self.champ.text.strip()
        if not url.startswith("http"):
            self.set_statut("Copie d'abord un lien YouTube, puis appuie sur Télécharger.")
            return
        self.bouton.disabled = True
        self.barre.value = 0
        self.paroles.text = ""
        threading.Thread(target=self.travail, args=(url,), daemon=True).start()

    def travail(self, url):
        try:
            dossier = self.dossier_sortie()

            def hook(d):
                if d["status"] == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate")
                    if total:
                        self.set_progres(d["downloaded_bytes"] / total * 100)
                elif d["status"] == "finished":
                    self.set_progres(100)

            opts = {
                "outtmpl": str(dossier / "%(title)s.%(ext)s"),
                "format": "bestaudio[ext=m4a]/bestaudio",  # léger, sans FFmpeg
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "windowsfilenames": True,
                "cachedir": False,
                "progress_hooks": [hook],
            }

            self.set_statut("Téléchargement de la musique…")
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                fichier = Path(info["requested_downloads"][0]["filepath"])

            artiste, titre = separer_artiste_titre(info)
            self.set_statut(f"Recherche des paroles : {artiste} - {titre}")
            res = chercher_paroles(artiste, titre, info.get("duration"))

            if not res:
                self.set_paroles("Paroles introuvables pour cette musique.")
                self.set_statut(f"Musique téléchargée : {fichier.name}")
            else:
                synced = res.get("syncedLyrics") or ""
                plain = res.get("plainLyrics") or re.sub(
                    r"\[\d+:\d+(?:\.\d+)?\]\s*", "", synced)
                if synced:
                    fichier.with_suffix(".lrc").write_text(synced, encoding="utf-8")
                if plain:
                    try:
                        integrer_paroles(fichier, plain)
                    except Exception:
                        pass
                self.set_paroles(plain or "Pas de texte disponible.")
                self.set_statut(f"Terminé : {fichier.name}\nDossier : {fichier.parent}")

            scanner_media(fichier)
        except Exception as e:
            propre = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
            self.set_statut(f"Erreur : {propre}")
        finally:
            self.ui(setattr, self.bouton, "disabled", False)


if __name__ == "__main__":
    MusiqueParoles().run()
