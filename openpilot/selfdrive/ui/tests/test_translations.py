import ast
import functools
import json
import re
import string
from pathlib import Path
from typing import NamedTuple


from openpilot.common.basedir import BASEDIR
from openpilot.common.parameterized import parameterized
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.translations.potools import parse_po
from openpilot.system.ui.lib.display_translation import display_templates, native_text, translate_display
from openpilot.system.ui.lib.multilang import LANGUAGES_FILE, TRANSLATIONS_DIR, load_translations

PERCENT_PLACEHOLDER_RE = re.compile(r"%(?:n|\d+)")
BAD_ENTITY_RE = re.compile(r'@(\w+);')
LINE_NUMBER_REF_RE = re.compile(r'^#:\s+.+:\d+(?:\s|$)')
FORMATTER = string.Formatter()
PO_DIR = Path(str(TRANSLATIONS_DIR))
UNDERLINE_SOURCE_DIRS = ("openpilot/selfdrive/ui", "openpilot/system/ui", "openpilot/starpilot/ui")
# Widgets taking underline=tr("phrase"), and the (position, keyword) of the argument holding the text it is underlined in:
# GreyBigButton(text, value, ...) underlines in its subtitle `value`, never in the title `text`.
UNDERLINED_TEXT_ARG = {"GreyBigButton": (1, "value")}
# Intentional canary: proves the source scan still finds the onboarding notice, so the catalog test cannot pass on an
# empty scan. Update it together with mici/layouts/onboarding.py when upstream rewords that notice.
ONBOARDING_UNDERLINE = ("openpilot is not a self-driving car. You are fully responsible for driving the car.", "not a self-driving car")
# Catalogs this branch maintains; the other languages are translated upstream (see test_underline_phrase_is_in_shown_text).
MAINTAINED_LANGUAGES = frozenset({"zh-CHS"})

with LANGUAGES_FILE.open(encoding='utf-8') as f:
  TRANSLATION_LANGUAGES = json.load(f)


def extract_placeholders(text: str) -> list[str]:
  placeholders = PERCENT_PLACEHOLDER_RE.findall(text)

  try:
    parsed = list(FORMATTER.parse(text))
  except ValueError as e:
    raise AssertionError(f"invalid brace formatting in {text!r}: {e}") from e

  for _, field_name, format_spec, conversion in parsed:
    if field_name is None:
      continue

    token = "{"
    token += field_name
    if conversion:
      token += f"!{conversion}"
    if format_spec:
      token += f":{format_spec}"
    token += "}"
    placeholders.append(token)

  return sorted(placeholders)


def load_po_text(po_path: Path) -> str:
  return po_path.read_text(encoding='utf-8')


class UnderlineCall(NamedTuple):
  where: str
  sentence: str
  phrase: str


def call_name(func: ast.expr) -> str | None:
  return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None


def str_literal(node: ast.AST) -> str | None:
  return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def wrapped_literal(node: ast.AST, func: str) -> str | None:
  """The "..." of func("...")."""
  if isinstance(node, ast.Call) and call_name(node.func) == func and len(node.args) == 1 and not node.keywords:
    return str_literal(node.args[0])
  return None


def text_literal(node: ast.AST) -> str | None:
  """The source text of a label given as "..." or tr("..."); the label translates it again with tr_display()."""
  text = str_literal(node)
  return text if text is not None else wrapped_literal(node, "tr")


@functools.cache
def scan_underline_calls() -> tuple[tuple[UnderlineCall, ...], tuple[str, ...]]:
  """Every GreyBigButton("", sentence, underline=tr(phrase)) in the UI source, and the problems found on the way."""
  calls, problems = [], []
  for source_dir in UNDERLINE_SOURCE_DIRS:
    for path in sorted((Path(BASEDIR) / source_dir).rglob("*.py")):
      relative = path.relative_to(BASEDIR)
      # unit tests may pass literal phrases on purpose to exercise the widgets
      if "tests" in relative.parts:
        continue
      # A file that cannot be read or parsed is a problem like any other: functools.cache does not cache an exception, so
      # raising it here would rescan and fail every catalog test too, instead of only test_underline_calls_in_source.
      try:
        source = path.read_text(encoding='utf-8')
        if "underline" not in source:
          continue
        tree = ast.parse(source, filename=str(relative))
      except (OSError, SyntaxError, ValueError) as e:  # ValueError includes UnicodeDecodeError
        problems.append(f"{relative}: cannot scan it for underline phrases: {type(e).__name__}: {e}")
        continue
      for call in ast.walk(tree):
        # training_guide.Span(..., underline=...) is a bool style of a whole span, not a phrase within a sentence
        if not isinstance(call, ast.Call) or call_name(call.func) == "Span":
          continue
        for keyword in (kw for kw in call.keywords if kw.arg == "underline"):
          where = f"{relative}:{keyword.value.lineno}"
          if (phrase := wrapped_literal(keyword.value, "tr")) is None:
            # tr_noop() returns its argument unchanged, so it stays English just like a bare literal
            literal = str_literal(keyword.value) or wrapped_literal(keyword.value, "tr_noop")
            if literal is not None:
              problems.append(f"{where}: underline={ast.unparse(keyword.value)} stays English, so it is never found in the translated text; "
                              + f"pass tr({literal!r})")
            # Anything else (True/None, a name such as a subclass passing underline=underline through, an expression)
            # is not a phrase this scan can read; the call that builds the phrase is checked where it is a literal.
            continue
          widget = call_name(call.func)
          if widget not in UNDERLINED_TEXT_ARG:
            problems.append(f"{where}: add {widget}() to UNDERLINED_TEXT_ARG so its underline phrase {phrase!r} is checked")
            continue
          index, name = UNDERLINED_TEXT_ARG[widget]
          # *args up to the text's position hide which argument lands there
          unpacked = any(isinstance(arg, ast.Starred) for arg in call.args[:index + 1])
          node = None if unpacked else call.args[index] if len(call.args) > index else next((kw.value for kw in call.keywords if kw.arg == name), None)
          if node is None:
            if unpacked or any(kw.arg is None for kw in call.keywords):
              problems.append(f"{where}: cannot statically check the {widget}() text `{name}`, it is unpacked from *args/**kwargs; "
                              + f'pass it as "..." or tr("...") so its underline phrase {phrase!r} can be checked')
            else:
              problems.append(f"{where}: {widget}() is given no `{name}` text, so its underline phrase {phrase!r} has nothing to underline in")
            continue
          sentence = text_literal(node)
          if sentence is None:
            # Intentionally a failure rather than a skip: a text built any other way (a name, an f-string, a concatenation)
            # cannot be checked here, and skipping it would let its underline phrase silently drift out of the catalog.
            problems.append(f'{where}: pass the {widget}() text as "..." or tr("...") so its underline phrase {phrase!r} can be checked')
          elif phrase not in sentence:
            problems.append(f"{where}: underline phrase {phrase!r} is not in the {widget}() text {sentence!r}")
          else:
            calls.append(UnderlineCall(where, sentence, phrase))
  return tuple(calls), tuple(problems)


class TestTranslations(OpenpilotTestCase):
  @parameterized.expand(sorted(TRANSLATION_LANGUAGES.values()))
  def test_translation_file_exists(self, language_code: str):
    po_path = PO_DIR / f"app_{language_code}.po"
    assert po_path.exists(), f"missing translation file: {po_path}"

  @parameterized.expand(sorted(PO_DIR.glob("app_*.po")), ids=lambda p: p.name)
  def test_translation_placeholders_are_preserved(self, po_path: Path):
    _, entries = parse_po(po_path)
    language = po_path.stem.removeprefix("app_")

    for entry in entries:
      source_placeholders = extract_placeholders(entry.msgid)

      if entry.is_plural:
        plural_placeholders = extract_placeholders(entry.msgid_plural)
        message = (
          f"{language}: source plural placeholders do not match singular for "
          + f"{entry.msgid!r}: {source_placeholders} vs {plural_placeholders}"
        )
        assert plural_placeholders == source_placeholders, message

        for idx, msgstr in sorted(entry.msgstr_plural.items()):
          if not msgstr:
            continue

          translated_placeholders = extract_placeholders(msgstr)
          message = (
            f"{language}: plural form {idx} changes placeholders for {entry.msgid!r}: "
            + f"expected {source_placeholders}, got {translated_placeholders}"
          )
          assert translated_placeholders == source_placeholders, message
      else:
        if not entry.msgstr:
          continue

        translated_placeholders = extract_placeholders(entry.msgstr)
        message = (
          f"{language}: translation changes placeholders for {entry.msgid!r}: "
          + f"expected {source_placeholders}, got {translated_placeholders}"
        )
        assert translated_placeholders == source_placeholders, message

  @parameterized.expand(sorted(PO_DIR.glob("app_*.po")), ids=lambda p: p.name)
  def test_translation_refs_do_not_include_line_numbers(self, po_path: Path):
    for line in load_po_text(po_path).splitlines():
      assert not LINE_NUMBER_REF_RE.match(line), (
        f"{po_path.name}: line-number source reference found: {line}"
      )

  @parameterized.expand(sorted(PO_DIR.glob("app_*.po")), ids=lambda p: p.name)
  def test_translation_entities_are_valid(self, po_path: Path):
    matches = BAD_ENTITY_RE.findall(load_po_text(po_path))
    assert not matches, (
      f"{po_path.name}: found '@...;' entity typo(s): {', '.join(sorted(set(matches)))}"
    )

  def test_underline_calls_in_source(self):
    # Source problems fail here once, instead of in every catalog test below. This also checks the English text: the
    # phrase must be part of the sentence it underlines.
    calls, problems = scan_underline_calls()
    assert not problems, "\n".join(problems)
    found = {(call.sentence, call.phrase) for call in calls}
    assert ONBOARDING_UNDERLINE in found, f"the underline scan no longer finds the onboarding notice, only {sorted(found)}"

  @parameterized.expand(sorted(PO_DIR.glob("app_*.po")), ids=lambda p: p.name)
  def test_underline_phrase_is_in_shown_text(self, po_path: Path):
    # label.py underlines text.find(phrase), where the caller passed tr(phrase); its text is native_text(tr_display(sentence)),
    # so a phrase that is not in that text silently loses its underline.
    language = po_path.stem.removeprefix("app_")
    messages, _ = load_translations(po_path)
    templates = None  # built on the first checked phrase, so a catalog that skips them all never builds it
    mismatches = []
    for call in scan_underline_calls()[0]:
      # This branch maintains only the zh-CHS catalog. There a translated sentence with an untranslated phrase is the bug
      # this guards against, so every phrase is checked. The other catalogs are translated upstream: a phrase is checked
      # once it is translated, so upstream translating only the sentence first does not fail a catalog we do not maintain.
      if language not in MAINTAINED_LANGUAGES and not messages.get(call.phrase):
        continue
      if templates is None:
        templates = display_templates(messages)
      phrase = messages.get(call.phrase) or call.phrase  # tr(): an exact lookup, English while untranslated
      shown = native_text(translate_display(call.sentence, messages, templates))
      if phrase not in shown:
        mismatches.append(f"{call.where}: {language} underline {phrase!r} (tr of {call.phrase!r}) is not in the shown text {shown!r} "
                          + f"(tr_display of {call.sentence!r})")
    assert not mismatches, "\n".join(mismatches)
