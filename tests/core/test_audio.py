import threading
from pathlib import Path

from gametable.audio import AudioService, sound_url
from gametable.audio.api import AudioBackend
from gametable.audio.sim import SimAudioBackend


class Recorder(AudioBackend):
    def __init__(self):
        self.loaded, self.played = [], []
        self.event = threading.Event()

    def load(self, name, path):
        self.loaded.append(name)

    def play(self, name, volume):
        self.played.append((name, volume))
        self.event.set()


class Broken(AudioBackend):
    def open(self):
        raise RuntimeError("kein Audiogerät")

    def load(self, name, path):
        pass

    def play(self, name, volume):
        pass


def test_sound_url():
    assert sound_url("core/countdown") == "/static/sounds/countdown.wav"
    assert sound_url("pong/hit") == "/games/pong/sounds/hit.wav"


def test_service_loads_directory_and_plays_with_volume():
    rec = Recorder()
    svc = AudioService([rec, Broken()], volume=0.5)   # kaputtes Gerät darf den Rest nicht stören
    svc.start()
    try:
        svc.load_dir("pong", Path("src/gametable/games/pong/sounds"))
        svc.play("pong/hit", 0.8)
        assert rec.event.wait(2)
    finally:
        svc.stop()
    assert set(rec.loaded) == {"pong/hit", "pong/wall", "pong/goal"}
    assert rec.played == [("pong/hit", 0.4)]


def test_full_queue_drops_instead_of_blocking():
    svc = AudioService([Recorder()])          # nicht gestartet → Queue läuft voll
    for _ in range(100):
        svc.play("core/go")
    assert svc.dropped > 0


def test_sim_backend_publishes_url():
    sent = []
    SimAudioBackend(sent.append).play("pong/goal", 0.8)
    assert '"url": "/games/pong/sounds/goal.wav"' in sent[0]
