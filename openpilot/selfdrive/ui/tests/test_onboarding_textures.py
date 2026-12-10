import itertools
import threading
from pathlib import Path

import pytest

from openpilot.selfdrive.ui.layouts import onboarding, training_guide


def make_guide(loader):
  guide = object.__new__(training_guide.TrainingGuide)
  guide._children = []
  guide._loader = loader
  return guide


def test_release_unloads_textures_and_images_once(monkeypatch):
  unloaded = []
  monkeypatch.setattr(training_guide.rl, "unload_texture", lambda texture: unloaded.append(("texture", texture)))
  monkeypatch.setattr(training_guide.rl, "unload_image", lambda image: unloaded.append(("image", image)))

  loader = training_guide.TextureLoader()
  texture_a, texture_b = training_guide.rl.Texture(id=1), training_guide.rl.Texture(id=2)
  image = training_guide.rl.Image()
  loader._textures = {"a": texture_a, "b": texture_b}
  loader._images = {"c": image}
  loader.release()

  assert loader._textures == {}
  assert loader._images == {}
  assert unloaded == [("texture", texture_a), ("texture", texture_b), ("image", image)]

  loader.release()
  assert unloaded == [("texture", texture_a), ("texture", texture_b), ("image", image)]


def test_preload_thread_does_not_append_after_release(monkeypatch):
  loaded = []
  monkeypatch.setattr(training_guide.gui_app, "_load_image_from_path", loaded.append)
  loader = training_guide.TextureLoader()
  generation = loader._generation

  loader.release()
  loader._load(["a.png", "b.png", "c.png"], generation)

  assert loader._images == {}
  assert loaded == []


def test_hide_event_releases_textures(monkeypatch):
  unloaded = []
  monkeypatch.setattr(training_guide.rl, "unload_texture", unloaded.append)
  loader = training_guide.TextureLoader()
  texture = training_guide.rl.Texture(id=1)
  loader._textures = {"a": texture}
  guide = make_guide(loader)

  guide.hide_event()

  assert loader._textures == {}
  assert unloaded == [texture]


def test_onboarding_window_registers_guide_as_child(monkeypatch):
  created = []

  class FakeGuide:
    def __init__(self, completed_callback=None):
      self.rendered = False
      created.append(self)

    def render(self, rect):
      self.rendered = True

  monkeypatch.setattr(onboarding, "TrainingGuide", FakeGuide)

  window = object.__new__(onboarding.OnboardingWindow)
  window._children = []
  window._training_guide = None
  window._state = onboarding.OnboardingState.ONBOARDING
  window._rect = onboarding.rl.Rectangle(0, 0, 100, 100)

  window._render(None)

  assert created == [window._training_guide]
  assert window._training_guide in window._children
  assert window._training_guide.rendered


def test_onboarding_window_hide_event_releases_child_guide(monkeypatch):
  unloaded = []
  monkeypatch.setattr(training_guide.rl, "unload_texture", unloaded.append)
  loader = training_guide.TextureLoader()
  texture = training_guide.rl.Texture(id=1)
  loader._textures = {"a": texture}

  window = object.__new__(onboarding.OnboardingWindow)
  window._children = []
  window._child(make_guide(loader))
  window.hide_event()

  assert loader._textures == {}
  assert unloaded == [texture]


def test_release_while_preload_is_loading_discards_pending_image(monkeypatch):
  loading, resume = threading.Event(), threading.Event()
  unloaded = []

  def load(path):
    loading.set()
    assert resume.wait(2)
    return Path(path).name

  monkeypatch.setattr(training_guide.gui_app, "_load_image_from_path", load)
  monkeypatch.setattr(training_guide.rl, "unload_image", unloaded.append)
  loader = training_guide.TextureLoader()
  thread = threading.Thread(target=loader._load, args=(["pending", "unused"], loader._generation))
  thread.start()
  try:
    assert loading.wait(2)
    loader.release()
  finally:
    resume.set()
    thread.join(2)

  assert not thread.is_alive()
  assert loader._images == {}
  assert unloaded == ["pending"]


def test_first_texture_is_private_and_settings_review_constructs_fresh(monkeypatch):
  from openpilot.selfdrive.ui.layouts.settings import device

  monkeypatch.setattr(training_guide.TextureLoader, "queue", lambda self, paths: None)
  monkeypatch.setattr(training_guide.gui_app, "font", lambda _: training_guide.rl.Font())
  monkeypatch.setattr(training_guide.gui_app, "_load_image_from_path", lambda path: Path(path).name)
  monkeypatch.setattr(training_guide.gui_app, "_load_texture_from_image", lambda image: "private:" + image)

  def shared_texture(*args, **kwargs):
    raise AssertionError("Shared texture cache used for the first photo")

  monkeypatch.setattr(training_guide.gui_app, "texture", shared_texture)
  monkeypatch.setattr(training_guide.rl, "unload_texture", lambda texture: None)
  guides = []
  monkeypatch.setattr(device.gui_app, "push_widget", guides.append)
  owner = object.__new__(device.DeviceLayout)
  device.DeviceLayout._on_review_training_guide(owner)
  guides[0].hide_event()
  device.DeviceLayout._on_review_training_guide(owner)

  assert guides[0] is not guides[1]
  assert guides[0]._loader._textures == {}
  assert guides[1]._loader._textures == {"training/bg_welcome.png": "private:bg_welcome.png"}
  guides[1].hide_event()


DISTRACTED = "If you are distracted, StarPilot will show alerts of increasing severity, and you will be locked out from engaging."
LIMITED = "Keep in mind that StarPilot will not recognize certain scenarios including construction zones, close cut-ins, or pedestrians."
LANE_CHANGE = (
  "Keep in mind that it is not capable of checking if a lane change is safe. This is your job.",
  "Once initiated, StarPilot will change lanes regardless if another vehicle is present.",
)
ZH = {
  DISTRACTED: "如果您分心，StarPilot 会显示逐级加重的警报，并禁止您启用。",
  LIMITED: "请注意，StarPilot 无法识别某些场景，包括施工区域、近距离切入或行人。",
}
WRAP_SIZE, WRAP_WIDTH = 10, 154


def measure(_font, text, _size, _spacing=0):
  # at WRAP_SIZE: CJK 1em, latin 0.6em, space 0.3em
  return training_guide.rl.Vector2(sum(10 if not c.isascii() else 3 if c == " " else 6 for c in text), WRAP_SIZE)


def line_width(line):
  return sum(measure(None, text, WRAP_SIZE).x for text, _ in line)


def joined(line):
  return "".join(text for text, _ in line)


def overflowing(lines):
  return [(joined(line), line_width(line)) for line in lines if line_width(line) > WRAP_WIDTH]


@pytest.fixture
def fake_text(monkeypatch):
  monkeypatch.setattr(training_guide, "measure_text_cached", measure)
  monkeypatch.setattr(training_guide, "_font", lambda bold: None)
  monkeypatch.setattr(training_guide, "tr", lambda text: ZH.get(text, text))


def test_wrap_fills_lines_before_breaking_chinese_by_character(fake_text):
  spans = (training_guide.Span(DISTRACTED, underline=True), training_guide.Span(LIMITED, bold=True))
  lines = training_guide._wrap(spans, WRAP_SIZE, WRAP_WIDTH)
  translated = " ".join(ZH[span.text] for span in spans)

  assert overflowing(lines) == []
  # a word too wide for any line starts in the room left after "StarPilot", after a space underlined like its span
  assert lines[0] == [("如果您分心，StarPilot", spans[0]), (" ", spans[0]), ("会显示", spans[0])]
  # only the spaces at line breaks are dropped and every character keeps its style
  assert [joined(line) for line in lines if joined(line) not in translated] == []
  styled = [(c, span) for line in lines for text, span in line for c in text if c != " "]
  assert styled == [(c, span) for span in spans for c in ZH[span.text] if c != " "]
  # lines are full, short of less than one character
  char = measure(None, "字", WRAP_SIZE).x
  assert [(joined(line), line_width(line)) for line in lines[:-1] if WRAP_WIDTH - line_width(line) >= char] == []


def test_wrap_adds_nothing_to_a_line_without_room_for_a_character(fake_text):
  span = training_guide.Span("一" * 15 + " " + "二" * 16)
  lines = training_guide._wrap(span, WRAP_SIZE, WRAP_WIDTH)

  # 154 - 150 - 3 leaves 1 for the wide word, so neither its space nor an empty run ends the first line
  assert lines == [[("一" * 15, span)], [("二" * 15, span)], [("二", span)]]


def test_wrap_puts_the_next_word_after_the_rest_of_a_broken_word(fake_text):
  # the line after a break holds only the rest of the word, so the next word still fits on it
  first = training_guide.Span("一" * 16 + " 二")
  assert training_guide._wrap(first, WRAP_SIZE, WRAP_WIDTH) == [[("一" * 15, first)], [("一", first), (" ", first), ("二", first)]]

  tight = training_guide.Span("一" * 14 + " " + "二，" + "三" * 14 + " 四")
  assert training_guide._wrap(tight, WRAP_SIZE, WRAP_WIDTH) == [[("一" * 14, tight)], [("二，" + "三" * 13, tight)],
                                                                 [("三", tight), (" ", tight), ("四", tight)]]


def test_wrap_does_not_style_the_space_before_a_broken_word_of_another_span(fake_text):
  spans = (training_guide.Span("甲" * 10), training_guide.Span("乙" * 20, underline=True))
  lines = training_guide._wrap(spans, WRAP_SIZE, WRAP_WIDTH)

  # like any space between two spans, it is not underlined
  assert lines == [[("甲" * 10, spans[0]), (" ", training_guide.Span(" ")), ("乙" * 5, spans[1])], [("乙" * 15, spans[1])]]


def test_wrap_narrower_than_a_character_puts_one_on_each_line(fake_text, monkeypatch):
  calls = itertools.count()

  def measure_with_budget(*args):
    # fails a _wrap that never returns rather than hanging the test run
    assert next(calls) < 1000, "_wrap keeps measuring"
    return measure(*args)
  monkeypatch.setattr(training_guide, "measure_text_cached", measure_with_budget)

  span = training_guide.Span("一二 三 ab")
  for max_width in (5, 0, -1):
    # no empty runs or lines, and no line starts with a space
    assert training_guide._wrap(span, WRAP_SIZE, max_width) == [[(c, span)] for c in "一二三ab"]


def test_wrap_keeps_closing_punctuation_off_line_starts(fake_text):
  span = training_guide.Span("甲" * 10 + " " + "乙" * 5 + "，" + "丙" * 13 + "。" + "丁" * 3)
  lines = training_guide._wrap(span, WRAP_SIZE, WRAP_WIDTH)

  assert overflowing(lines) == []
  assert [joined(line) for line in lines if joined(line).startswith(("，", "。"))] == []
  # the room after "甲" * 10 takes 5 characters and a line 15, but each gives its last one to the punctuation after it
  assert lines == [[("甲" * 10, span), (" ", span), ("乙" * 4, span)], [("乙，" + "丙" * 12, span)], [("丙。丁丁丁", span)]]

  # a run of closing punctuation moves down whole, with the character before it
  run = training_guide.Span("三" * 14 + "？」" + "四" * 3)
  assert training_guide._wrap(run, WRAP_SIZE, WRAP_WIDTH) == [[("三" * 13, run)], [("三？」四四四", run)]]

  # half width closing punctuation too
  half = training_guide.Span("一" * 15 + ",二")
  assert training_guide._wrap(half, WRAP_SIZE, WRAP_WIDTH) == [[("一" * 14, half)], [("一,二", half)]]

  # if the room left on a line only takes the character before the punctuation, both start the next line
  tight = training_guide.Span("一" * 14 + " " + "二，" + "三" * 14)
  assert training_guide._wrap(tight, WRAP_SIZE, WRAP_WIDTH) == [[("一" * 14, tight)], [("二，" + "三" * 13, tight)], [("三", tight)]]

  # a whole line with room for one character keeps it rather than being left empty
  narrow = training_guide.Span("一，二")
  assert training_guide._wrap(narrow, WRAP_SIZE, 15) == [[("一", narrow)], [("，", narrow)], [("二", narrow)]]


def test_wrap_breaks_english_only_at_spaces(fake_text):
  lines = training_guide._wrap(LANE_CHANGE, WRAP_SIZE, WRAP_WIDTH)

  assert overflowing(lines) == []
  assert [text for line in lines for text, _ in line if text != " "] == " ".join(LANE_CHANGE).split()
  assert " ".join("".join(text for text, _ in line) for line in lines) == " ".join(LANE_CHANGE)
