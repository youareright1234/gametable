import threading

from gametable.display.canvas import Canvas
from gametable.display.matrix.api import MatrixBackend, MatrixOutput


class Recorder(MatrixBackend):
    def __init__(self, physical: bool) -> None:
        super().__init__(2, 1)
        self.physical = physical
        self.written: list[bytes] = []
        self.event = threading.Event()

    def write(self, rgb: bytes) -> None:
        self.written.append(rgb)
        self.event.set()


def _frame(rgb):
    c = Canvas(2, 1)
    c.set(0, 0, rgb)
    c.set(1, 0, rgb)
    return c.freeze()


def test_brightness_is_clamped_to_max():
    out = MatrixOutput([], brightness=0.9, max_brightness=0.5, gamma=1.0, power_budget_a=100)
    assert out.brightness == 0.5
    assert out.physical_bytes(_frame((255, 255, 255))) == bytes([128] * 6) + bytes(12)   # Felder aus


def test_power_budget_scales_down():
    # 2 LEDs weiß bei voller Helligkeit ≈ 120 mA; Budget 60 mA → etwa halbiert
    out = MatrixOutput([], brightness=1.0, max_brightness=1.0, gamma=1.0, power_budget_a=0.06)
    data = out.physical_bytes(_frame((255, 255, 255)))
    assert max(data) <= 128
    assert out.stats().limited == 1


def test_sim_gets_raw_frame_and_hardware_gets_processed():
    sim, hw = Recorder(physical=False), Recorder(physical=True)
    out = MatrixOutput([sim, hw], brightness=0.5, max_brightness=0.5, gamma=1.0, power_budget_a=100)
    c = Canvas(2, 1)
    c.set(0, 0, (200, 100, 0))
    c.set(1, 0, (200, 100, 0))
    c.lamp(3, (200, 0, 0))
    out.start()
    try:
        out.show(c.freeze())
        assert hw.event.wait(2)
    finally:
        out.stop()
    assert sim.written[0] == bytes((200, 100, 0) * 2) + bytes(6) + bytes((200, 0, 0)) + bytes(3)   # Feld S
    assert hw.written[0] == bytes((100, 50, 0) * 2) + bytes(6) + bytes((100, 0, 0)) + bytes(3)


def test_lamps_count_into_power_budget():
    out = MatrixOutput([], brightness=1.0, max_brightness=1.0, gamma=1.0, power_budget_a=0.06)
    c = Canvas(2, 1)
    for number in (1, 2, 3, 4):
        c.lamp(number, (255, 255, 255))
    out.physical_bytes(c.freeze())
    assert out.stats().limited == 1


def test_sim_backend_sends_lamps_left_to_right():
    from gametable.display.matrix.sim import SimMatrixBackend

    sent = []
    b = SimMatrixBackend(2, 1, sent.append)
    c = Canvas(2, 1)
    c.lamp(4, (1, 2, 3))
    c.lamp(1, (4, 5, 6))
    f = c.freeze()
    b.write(f.data + f.lamps)
    assert sent[0] == bytes((1, 2, 1)) + bytes(6) + bytes((4, 5, 6)) + bytes(6) + bytes((1, 2, 3))
