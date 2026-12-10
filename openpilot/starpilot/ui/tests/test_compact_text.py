from dataclasses import replace
from unittest.mock import patch

import pytest

from openpilot.starpilot.ui import compact_text, speed_limit_widget
from openpilot.starpilot.ui.onroad_state import slc_controls
from openpilot.starpilot.ui.presentation import Profile
from openpilot.starpilot.ui.settings_state import Destination, destination_label
from openpilot.starpilot.ui.speed_limit_widget import SpeedLimitWidget
from openpilot.starpilot.ui.tests.test_unified_speed_native import drawing as drawing, fonts, foreground_calls, state
from openpilot.system.ui.lib.display_translation import DisplayText

CATALOG = {"Lane Change Speed": "变道速度", "Accept": "接受"}


def fake_translation(text):
  return CATALOG.get(text, text)


def test_joined_keeps_value_and_description_separate_and_skips_empty_parts():
  assert compact_text.joined("Auto", "Saved; custom display is off") == "Auto · Saved; custom display is off"
  assert compact_text.joined("On", "") == "On"
  assert compact_text.joined("", "Reason") == "Reason"


def test_step_label_translates_the_label_before_lowercasing_it():
  with patch.object(compact_text, "tr_display", fake_translation):
    label = compact_text.step_label("Lane Change Speed", " +")
    untranslated = compact_text.step_label("Parked Brightness", " -")
  assert label == "变道速度 +" and isinstance(label, DisplayText)
  assert untranslated == "parked brightness -"


def test_slc_button_labels_translate_before_capitalizing():
  with patch.object(speed_limit_widget, "tr_display", fake_translation):
    assert speed_limit_widget.capitals("Accept") == "接受"
    assert speed_limit_widget.capitals("Reject") == "REJECT"


@pytest.mark.parametrize("prompt_open", [False, True])
def test_large_slc_labels_translate_before_capitalizing(prompt_open, drawing):
  # C3/C3X draw the horizon card: wheel hints while the notice is closed, buttons once the prompt is open.
  current = state(slc_prompt_open=prompt_open, slc_wheel_confirmation_available=True)
  controls = slc_controls(Profile.LARGE, current)
  labels = {"Accept": "接受", "Reject": "拒绝"}
  horizon = SpeedLimitWidget._render_horizon_confirmation

  def vertical_ink(text, role, size):
    # Like CJK glyphs, the translated labels reach lower than Latin capitals.
    return 0, size * (.75 if text.isascii() else .9)

  def render(translations=labels, buttons=controls):
    font = fonts(Profile.LARGE)
    font.vertical_ink = vertical_ink
    drawing["wheel_key"].reset_mock()
    with (patch.object(speed_limit_widget, "tr_display", lambda text: translations.get(text, text)),
          patch.object(speed_limit_widget, "slc_controls", lambda *_: buttons),
          patch.object(SpeedLimitWidget, "_render_horizon_confirmation", autospec=True, side_effect=horizon) as spy):
      SpeedLimitWidget(font, Profile.LARGE).render_confirmation(current)
    spy.assert_called_once()
    return [call.args for call in foreground_calls(font.draw)], [call.args[1] for call in drawing["wheel_key"].call_args_list]

  rows, keys = render()
  texts = [row[0] for row in rows]
  assert "ACCEPT" not in texts and "REJECT" not in texts
  if not prompt_open:
    assert texts[-2:] == ["接受", "拒绝"]
    # Each wheel key sits as far from its label as in English only if the row is laid out with the drawn text.
    english_rows, english_keys = render({})
    gaps = [row[3] - key for row, key in zip(rows[-2:], keys, strict=True)]
    english_gaps = [row[3] - key for row, key in zip(english_rows[-2:], english_keys, strict=True)]
    assert gaps == pytest.approx(english_gaps)
    return
  assert texts == ["NEW LIMIT", "接受", "55", "拒绝", "NEW LIMIT"]
  # The label and number are centered in their button only if its height is measured on the drawn label.
  _, top, _, bottom = controls[0].bounds
  label, number = rows[1:3]
  label_top = label[4] + vertical_ink(*label[:3])[0]
  number_bottom = number[4] + vertical_ink(*number[:3])[1]
  assert label_top + number_bottom == pytest.approx(top + bottom)
  # 80 px buttons (56 px for text, which still fits the 55) are too narrow for ACCEPT and REJECT but not for 接受 and 拒绝, which keep their size.
  narrow = tuple(replace(control, bounds=(*control.bounds[:2], control.bounds[0] + 80, control.bounds[3])) for control in controls)
  narrow_rows, _ = render(buttons=narrow)
  assert [narrow_rows[i][2] for i in (1, 3)] == pytest.approx([rows[i][2] for i in (1, 3)])


def test_unavailable_notice_names_destinations_by_their_menu_label():
  assert destination_label(Destination.FORCE_DRIVE) == "Force Drive State"
  assert destination_label(Destination.APPEARANCE) == "Visuals"
  assert destination_label(Destination.SOUNDS) == "Sounds & Alerts"
  assert destination_label(Destination.FIREHOSE) == "Firehose"
