"""The Run (JD -> ChatGPT chat box -> Blake Alt+Q) against simulated windows (any OS)."""
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

fake_gui = types.ModuleType("pyautogui")
fake_clip = types.ModuleType("pyperclip")


class FailSafeException(Exception):
    pass


fake_gui.FailSafeException = FailSafeException
sys.modules["pyautogui"] = fake_gui
sys.modules["pyperclip"] = fake_clip

from autobid2 import runner as R, winapi as W  # noqa: E402
from autobid2.config import Settings  # noqa: E402
from autobid2.detect import anchor, detect_chatgpt  # noqa: E402
from autobid2.uia import Node  # noqa: E402
from autobid2.ocr import Line, Word  # noqa: E402
from autobid2.form_logic import Field  # noqa: E402
from autobid2.profile import parse_profile  # noqa: E402

PROFILE = parse_profile("Name: Jane Doe\nEmail: jane@example.com\nAuthorized to work in the US: Yes\n"
                        "Experience: 7 years of Python at Globex\n")
FORM_ANSWER = '{"answers": {"3": "LinkedIn", "4": "I build agent workflows in Python at Globex."}}'


COUNTRIES = ["Afghanistan", "Albania", "Algeria", "Argentina", "Australia", "Austria", "Belgium", "Brazil", "Canada",
             "Chile", "China", "Denmark", "Egypt", "Finland", "France", "Germany", "India", "Ireland", "Italy",
             "Japan", "Mexico", "Netherlands", "Norway", "Poland", "Spain", "Sweden", "Ukraine",
             "United Kingdom", "United States", "Uruguay"]
POPUP = (16, 371, 300, 371 + 8 * 30)                     # where the open list appears (page-area coordinates)


def make_form():
    return [Field(0, "text", "First Name *", required=True),
            Field(1, "text", "Email *", required=True, value="prefilled@site.com"),
            Field(2, "radio", "Are you legally authorized to work in the United States? *", ["Yes", "No"], True),
            Field(3, "select", "How did you hear about us?", ["LinkedIn", "Referral", "Other"]),
            Field(4, "textarea", "Why do you want to work at Livefront?"),
            Field(5, "select", "Gender", ["Male", "Female", "Decline To Self Identify"]),
            Field(6, "checkbox", "I acknowledge the privacy policy *", required=True, value=False)]

CONTENT_TOP = 110                                        # page area starts below the tab strip / address bar
VIEW_H = 900 - CONTENT_TOP
RESUME_ROW_Y = 1500                                      # page y of the "Attach" row: needs scrolling to see

ATTACH_RECT = (300, 500, 380, 530)                       # the job page's resume "Attach" button (screen)
ATTACH_CENTER = (340, 515)
DIALOG = 3                                               # hwnd of the Windows "Open" file window
OPEN_BTN = (900, 700, 980, 730)                          # its Open button (screen)
from tests.test_detect import BOX, BTN_CENTER, ROOT, TPL, fake_window  # noqa: E402

COPY_TPL = Image.open(ROOT / "templates/copy_code.png").convert("RGB")
COPY_POS = (1000, 300)                                   # where the answer's Copy code icon appears
COPY_CENTER = (COPY_POS[0] + 11, COPY_POS[1] + 11)
ANSWER = ('{"name": "Jane Doe", "target_company": "Livefront", "target_role": "Agentic Engineer", '
          '"cover_letter": {"body": ["Dear team, ..."]}}')
_det = detect_chatgpt(fake_window(), TPL)
LOCKS = {"chat_box": anchor(_det.chat_box, 1400, 900), "send_button": anchor(_det.send_button, 1400, 900)}

PAGE = ("LinkedIn\nJobs\nAgentic Engineer\nLivefront · Remote USA\nAbout the job\n"
        + "".join(f"We are looking for an engineer (point {i}) with experience in Python and agents.\n" for i in range(6))
        + "Requirements: 3-5 years of experience, strong skills.\n"
        + "".join(f"Team and role detail number {i}.\n" for i in range(10))
        + "Similar jobs\nOther job 1\nOther job 2\n© 2026 LinkedIn")

FAKE_BLAKE = '''
import json, os, re
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
def load_state():
    with open(os.path.join(ROOT_DIR, ".blake_state.json"), encoding="utf-8") as f:
        return json.load(f)
def discover_profiles():
    out = []
    for n in sorted(os.listdir(ROOT_DIR)):
        f = os.path.join(ROOT_DIR, n)
        if os.path.isfile(os.path.join(f, "prompt.txt")):
            out.append({"id": n, "folder": f, "txt_path": os.path.join(f, "prompt.txt"), "name": n})
    return out
def parse_resume_json(t): return json.loads(t)
def prepare_document_json(d, k): return d
def sanitize(t): return t
def normalize(t): return t.lower()
class Engine: pass
'''


class World:
    def __init__(self):
        self.clipboard = ""
        self.focused = None
        self.keys, self.clicks = [], []
        self.pasted = None
        self.in_box = False
        self.upload_frames = 4         # grabs showing the grey (disabled) arrow after pasting
        self.ignore_clicks = 0         # send clicks ChatGPT swallows
        self.sent = False
        self.send_clicks = 0
        self.gen_frames = 6            # grabs showing the STOP button while ChatGPT writes
        self.copy_clicks = 0
        self.dialog = False            # Windows file window open?
        self.dialog_text = ""
        self.dialog_dir = ""           # folder the file window currently shows
        self.open_clicks = 0
        self.uploaded = ""             # file name the job page shows after uploading
        self.attach_works = True
        self.page_has_button = True
        self.offset = 0                # how far the job page is scrolled down (page pixels)
        self.drags, self.gpt_scrolls = 0, 0   # ChatGPT: mouse selections, wheel scrolls
        self.text_answer = False       # ChatGPT wrote the JSON as text: no Copy code button, select it
        self.old_copy = ""             # the Copy button on screen belongs to an EARLIER answer (this JSON)
        self.page_h = 2600
        self.round = 0                 # ChatGPT conversation rounds: 0 = resume, 1 = form questions
        self.round_answers = {}
        self.form_values = {}          # field id -> value filled in the job page
        self.form_reads = 0
        self.dd_box = None             # the dropdown box on screen (page-area coordinates)
        self.dd_open = False
        self.dd_filter = ""
        self.dd_scroll = 0
        self.dd_selected = ""

    def page(self):
        nodes = [Node("TextControl", "Apply for this job", (0, 0, 1, 1)),
                 Node("TextControl", "Resume/CV *", (300, 470, 400, 490))]
        if self.page_has_button:
            nodes.append(Node("ButtonControl", "Attach", ATTACH_RECT))
        nodes += [Node("ButtonControl", "Dropbox", (400, 500, 480, 530)),
                  Node("TextControl", "Cover Letter", (300, 560, 400, 580)),
                  Node("ButtonControl", "Attach", (300, 590, 380, 620))]
        if self.uploaded:
            nodes.insert(3, Node("TextControl", self.uploaded, (300, 500, 500, 520)))
        nodes += [Node("TextControl", f"Line {i}", (0, 0, 1, 1)) for i in range(20)]
        return nodes

    # ---- job page as OCR sees it --------------------------------------------------------------
    def page_lines(self):
        """(page_y, words) of the job page, top to bottom."""
        rows = [(40, ["Agentic", "Engineer"]), (80, ["Livefront", "·", "Remote"]), (200, ["About", "the", "job"])]
        rows += [(260 + 40 * i, ["We", "build", "apps", f"#{i}"]) for i in range(25)]
        rows += [(1440, ["Resume/CV", "*"])]
        if self.page_has_button:
            rows += [(RESUME_ROW_Y, ["Attach", "Dropbox", "Google", "Drive", "Enter", "manually"])]
        if self.uploaded:
            rows += [(1530, self.uploaded.replace("_", " ").split())]          # OCR reads _ as spaces
        rows += [(1700, ["Cover", "Letter"]), (1760, ["Attach", "Dropbox"]), (2400, ["Submit", "application"])]
        return rows

    def ocr_lines(self):
        """Lines visible right now, in coordinates of the page-area screenshot."""
        out = []
        for page_y, words in self.page_lines():
            y = page_y - self.offset
            if 0 <= y < VIEW_H - 20:
                ws, x = [], 100
                for t in words:
                    ws.append(Word(t, (x, y, x + 10 * len(t), y + 18)))
                    x += 10 * len(t) + 8
                out.append(Line(ws))
        return out

    def attach_screen_rect(self):
        y = CONTENT_TOP + RESUME_ROW_Y - self.offset
        return (100, y, 160, y + 18)                     # the word "Attach" on screen

    def scroll(self, delta):
        if self.focused == 2:                              # ChatGPT's conversation, not the job page
            self.gpt_scrolls += 1
            return
        if self.dd_open:
            self.dd_scroll = max(0, min(max(0, len(self.dd_items()) - 8), self.dd_scroll - delta // 120))
            return
        self.offset = max(0, min(self.page_h - VIEW_H, self.offset - delta // 120 * 100))

    def read_form(self, hwnd, budget=25.0, read_dropdowns=True):
        self.form_reads += 1
        fields = make_form()
        for f in fields:
            if f.id in self.form_values:
                f.value = self.form_values[f.id]
        return fields

    def fill_field(self, f, value):
        assert self.focused == 1, "filling while the job page is not in front"
        self.form_values[f.id] = value
        return "filled"

    # ---- a dropdown (opens a list of 8 visible options, scrolls, filters when typed into) -------
    def dd_items(self):
        return [c for c in COUNTRIES if self.dd_filter.lower() in c.lower()]

    def dd_visible(self):
        return self.dd_items()[self.dd_scroll:self.dd_scroll + 8]

    def dd_lines(self):
        out = []
        for i, c in enumerate(self.dd_visible()):
            out.append(Line([Word(c, (10, 6 + 30 * i, 10 + 9 * len(c), 20 + 30 * i))]))
        return out

    def write(self, text, interval=0.0):
        self.keys.append((self.focused, f"write:{text}"))
        if self.dd_open:
            self.dd_filter, self.dd_scroll = text, 0

    def press(self, key):
        self.keys.append((self.focused, key))
        if self.dd_open and key == "esc":
            self.dd_open = False
            return
        if self.dd_open and key == "enter":
            items = self.dd_items()
            self.dd_selected = items[0] if items else self.dd_selected
            self.dd_open = False
            return
        if key == "enter" and self.focused == DIALOG and self.dialog:
            self.dialog_open_clicked()

    def hotkey(self, *k):
        combo = "+".join(k)
        self.keys.append((self.focused, combo))
        if combo == "ctrl+v" and self.focused == DIALOG:
            self.dialog_text = self.clipboard
        if combo == "ctrl+c" and self.focused == 1:
            self.clipboard = PAGE
        if combo == "ctrl+c" and self.focused == 2 and self.text_answer and self.drags:
            # the first, short selection only reaches the middle of the JSON; the next one all of it
            ans = self.round_answers.get(self.round, ANSWER)
            older = (self.old_copy + "\n") if self.old_copy else ""       # long selections reach older answers too
            self.clipboard = (ans[len(ans) // 2:] if self.drags == 1 else
                              older + 'PROMPT {"example": 1}\nSure - here is the JSON:\n' + ans + "\nGood luck!")
        if combo == "ctrl+v" and self.focused == 2 and self.in_box:
            if self.sent:                                  # a new message after a finished answer
                self.round += 1
                self.sent, self.upload_frames, self.gen_frames = False, 4, 6
            self.pasted = self.clipboard
        if combo == "ctrl+shift+;" and self.focused == 2 and self.answered:
            self.clipboard = self.round_answers.get(self.round, ANSWER)

    @property
    def answered(self):
        return self.sent and self.gen_frames <= 0

    def button(self):
        if self.sent:
            return "idle" if self.answered else "stop"
        if self.pasted:
            return "grey" if self.upload_frames > 0 else "ready"
        return "idle"

    def dialog_open_clicked(self):
        """What the Windows file window does when Open is clicked."""
        self.open_clicks += 1
        text = self.dialog_text
        target = Path(text) if Path(text).is_absolute() else Path(self.dialog_dir or ".") / text
        if target.is_dir():
            self.dialog_dir, self.dialog_text = str(target), ""          # go into the folder
        elif target.is_file():
            self.dialog = False
            self.uploaded = target.name

    def click(self, x, y):
        self.clicks.append((self.focused, x, y))
        if self.focused == DIALOG and self.dialog and OPEN_BTN[0] <= x < OPEN_BTN[2] and OPEN_BTN[1] <= y < OPEN_BTN[3]:
            self.dialog_open_clicked()
            return
        if self.focused == 1 and self.dd_open:
            px, py = x - POPUP[0], y - CONTENT_TOP - POPUP[1]
            if 0 <= px < POPUP[2] - POPUP[0] and 0 <= py < POPUP[3] - POPUP[1]:
                vis = self.dd_visible()
                i = py // 30
                if i < len(vis):
                    self.dd_selected = vis[i]
                    self.dd_open = False
                    return
        if self.focused == 1 and self.dd_box and not self.dd_open:
            bl, bt, br, bb = self.dd_box
            if bl <= x < br and bt + CONTENT_TOP <= y < bb + CONTENT_TOP:
                self.dd_open, self.dd_filter, self.dd_scroll = True, "", 0
                return
        l, t, r, b = self.attach_screen_rect()
        if self.focused == 1 and l <= x < r and t <= y < b and self.attach_works and self.page_has_button:
            self.dialog = True
            return
        if self.focused == 2 and abs(x - COPY_CENTER[0]) <= 4 and abs(y - COPY_CENTER[1]) <= 4:
            self.copy_clicks += 1
            if self.answered:
                self.clipboard = self.old_copy or self.round_answers.get(self.round, ANSWER)
            return
        if self.focused == 2 and abs(x - BTN_CENTER[0]) <= 6 and abs(y - BTN_CENTER[1]) <= 6:
            self.send_clicks += 1
            if self.button() == "ready":
                if self.ignore_clicks:
                    self.ignore_clicks -= 1
                else:
                    self.sent = True
            return
        bx, by, bw, bh = BOX
        self.in_box = self.focused == 2 and bx <= x < bx + bw and by <= y < by + bh

    def grab(self, bbox=None, all_screens=False):
        if bbox and bbox[1] == CONTENT_TOP and self.focused == 1:          # job page area
            img = Image.new("RGB", (bbox[2] - bbox[0], bbox[3] - bbox[1]), "white")
            d = ImageDraw.Draw(img)
            for ln in self.ocr_lines():
                d.rectangle(ln.rect, fill=(30, 30, 30))
            if self.dd_open:                                # the open list, different for each scroll position
                d.rectangle(POPUP, fill=(235, 235, 235), outline=(90, 90, 90))
                for ln in self.dd_lines():
                    x0, y0, x1, y1 = ln.rect
                    d.rectangle((x0 + POPUP[0], y0 + POPUP[1], x1 + POPUP[0], y1 + POPUP[1]), fill=(40, 40, 40))
            return img
        win = fake_window()
        state = self.button()
        if self.pasted and not self.sent:               # pasted text in the chat box
            ImageDraw.Draw(win).rectangle((BOX[0] + 20, BOX[1] + 15, BOX[0] + 500, BOX[1] + 30), fill=(230, 230, 230))
        r = TPL["ready"]
        pos = (BTN_CENTER[0] - r.width // 2, BTN_CENTER[1] - r.height // 2)
        if state == "ready":
            win.paste(r, pos)
        elif state == "grey":                           # disabled arrow while uploading
            win.paste(r.convert("L").point(lambda v: v if v > 150 else int(v * 0.9 + 20)).convert("RGB"), pos)
            self.upload_frames -= 1
        if self.answered:                               # the answer's code block header with Copy code
            win.paste(COPY_TPL, COPY_POS)
        if state == "stop":                             # white circle + black square while generating
            self.gen_frames -= 1
            d = ImageDraw.Draw(win)
            d.ellipse((BTN_CENTER[0] - 18, BTN_CENTER[1] - 18, BTN_CENTER[0] + 18, BTN_CENTER[1] + 18), fill=(32, 32, 32))
            d.ellipse((BTN_CENTER[0] - 17, BTN_CENTER[1] - 17, BTN_CENTER[0] + 17, BTN_CENTER[1] + 17), fill=(240, 240, 240))
            d.rectangle((BTN_CENTER[0] - 6, BTN_CENTER[1] - 6, BTN_CENTER[0] + 6, BTN_CENTER[1] + 6), fill=(20, 20, 20))
        return win


class RunTest(unittest.TestCase):
    def setUp(self):
        __import__("autobid2.mail", fromlist=["USED"]).USED.clear()   # codes used by earlier tests
        __import__("autobid2.runner", fromlist=["COPIED"]).COPIED.clear()   # JSONs copied by earlier tests
        _lr = __import__("autobid2.runner", fromlist=["LAST_RESUME"]).LAST_RESUME
        if _lr.is_file():
            _lr.unlink()
        self.w = w = World()
        fake_gui.hotkey, fake_gui.click = w.hotkey, w.click
        fake_gui.moveTo = lambda *a, **k: None
        fake_gui.mouseDown = lambda *a, **k: setattr(w, "drags", w.drags + 1)
        fake_gui.mouseUp = lambda *a, **k: None
        fake_gui.press = w.press
        R.uia.page_nodes = lambda hwnd, budget=12.0: w.page()
        R.uia.scroll_into_view = lambda node: True
        R.uia.current_rect = lambda node: node.rect
        R.uia.thread_init = lambda: __import__("contextlib").nullcontext()
        R.uia.document_rect = lambda hwnd: None
        R.uia.available = lambda: False
        R.ocr.available = lambda: True
        R.ocr.recognize = lambda img: w.dd_lines() if w.dd_open else w.ocr_lines()
        fake_gui.scroll = w.scroll
        fake_gui.write = w.write
        R.form_uia.read_form = w.read_form
        R.form_uia.fill_field = w.fill_field
        fake_clip.copy = lambda t: setattr(w, "clipboard", t)
        fake_clip.paste = lambda: w.clipboard
        R.ImageGrab.grab = w.grab
        w.classic_dialog = True
        self.saved = (W.is_window, W.activate, W.visible_rect, W.window_pid, W.all_dialogs, W.dialog_open,
                      W.dialog_set_filename, W.dialog_get_filename, W.dialog_open_button_rect, W.dialog_press_open,
                      W.owner_of, W.foreground, W.describe)
        # like real Chrome: the file window comes from a DIFFERENT process, but is owned by the browser window
        W.window_pid = lambda h: {DIALOG: 9999, 7: 5555}.get(h, 4242)
        W.owner_of = lambda h: 1 if h == DIALOG else 0
        W.foreground = lambda: w.focused or 0
        W.describe = lambda h: f"window {h}"
        w.other_dialogs = []
        W.all_dialogs = lambda: w.other_dialogs + ([DIALOG] if w.dialog else [])
        W.dialog_open = lambda h: h == DIALOG and w.dialog
        W.dialog_set_filename = lambda h, t: (setattr(w, "dialog_text", t), True)[1] if w.classic_dialog else False
        W.dialog_get_filename = lambda h: w.dialog_text
        W.dialog_open_button_rect = lambda h: OPEN_BTN if w.classic_dialog else None
        W.dialog_press_open = lambda h: False
        W.is_window = lambda h: h in (1, 2, DIALOG)
        W.activate = lambda h, timeout=2.0: setattr(w, "focused", h) or True
        W.visible_rect = lambda h: (0, 0, 1400, 900)
        self.tmp = tempfile.TemporaryDirectory()
        b = Path(self.tmp.name) / "Blake"
        (b / "JaneDoe").mkdir(parents=True)
        (b / "blake.py").write_text(FAKE_BLAKE)
        (b / "html_export.py").write_text(
            "def make_exporter(d):\n"
            "    def ex(data, path, kind='resume'):\n"
            "        open(path, 'w').write(kind + ' for ' + data['name'])\n"
            "    return ex\n")
        self.out = Path(self.tmp.name) / "Profiles"
        (b / "JaneDoe" / "prompt.txt").write_text("PROMPT FOR JANE", encoding="utf-8")
        (b / ".blake_state.json").write_text('{"profile_id": "JaneDoe"}')
        self.blake = b
        self.locks, self.copy_tpl = dict(LOCKS), COPY_TPL
        self.profile = None

    def tearDown(self):
        (W.is_window, W.activate, W.visible_rect, W.window_pid, W.all_dialogs, W.dialog_open,
         W.dialog_set_filename, W.dialog_get_filename, W.dialog_open_button_rect, W.dialog_press_open,
         W.owner_of, W.foreground, W.describe) = self.saved
        self.tmp.cleanup()

    def run_it(self, **kw):
        opts = dict(blake_dir=str(self.blake), blake_output_root=str(self.out), action_delay=0, copy_timeout=0.3, paste_confirm_timeout=2,
                    poll_interval=0.01, send_confirm_secs=0.5, send_ready_timeout=3, answer_timeout=10,
                    dialog_timeout=2, manual_attach_timeout=6, verify_timeout=4, bid_attach=True, drag_hold_secs=(0.05, 0.05, 0.05), form_ext_only=False)
        opts.update(kw)
        s = Settings(**opts)
        events = []
        def emit(k, **d):
            events.append((k, d))
            if k == "need_user":                        # you click the upload button 0.5 s later
                threading.Timer(0.5, lambda: setattr(self.w, "dialog", True)).start()
        R.Runner(s, W.WindowInfo(1, "Job"), W.WindowInfo(2, "ChatGPT"), TPL,
                 emit, threading.Event(),
                 locks=self.locks, copy_tpl=self.copy_tpl, profile=self.profile).run()
        return [d for k, d in events if k == "done"][0]["result"], events

    def test_full_run(self):
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        prompt = self.w.pasted
        self.assertTrue(prompt.startswith("PROMPT FOR JANE\n\nJOB_DESCRIPTION:\nLinkedIn"))
        self.assertIn("Requirements", prompt)
        self.assertNotIn("Similar jobs", prompt)                     # clutter cut
        focused_click = [c for c in self.w.clicks if c[0] == 2][0]
        self.assertTrue(BOX[0] <= focused_click[1] < BOX[0] + BOX[2])  # clicked inside the chat box
        self.assertNotIn("alt+q", [k for _, k in self.w.keys])       # Blake mode: no useless Alt+Q
        done = [d["key"] for k, d in events if k == "step" and d["status"] == "done"]
        self.assertEqual(done, [k for k, _ in R.STEPS])
        self.assertEqual(result["profile"], "JaneDoe")
        self.assertTrue(self.w.sent)
        self.assertEqual(self.w.send_clicks, 1)          # clicked once, only after the arrow turned blue
        self.assertEqual(self.w.copy_clicks, 1)          # Copy code clicked once, after the answer finished
        self.assertEqual(self.w.clipboard, ANSWER)       # JSON left on the clipboard
        self.assertEqual(result["json_text"], ANSWER)
        folder = self.out / "jane doe" / "Livefront_Agentic Engineer"          # Blake's folder layout
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["Jane_Doe_Resume.pdf", "cover_letter.pdf", "resume.pdf"])
        self.assertEqual((folder / "cover_letter.pdf").read_text(), "cover-letter for Jane Doe")
        self.assertTrue(any(k == "files" for k, _ in events))
        self.assertNotIn("alt+1", [k for _, k in self.w.keys])                   # Blake mode: no useless Alt+1
        # bid: scrolled down to the RESUME Attach (not the cover-letter one), clicked it, chose the PDF
        self.assertGreater(self.w.offset, 0)
        self.assertEqual(self.w.uploaded, "Jane_Doe_Resume.pdf")
        self.assertTrue(result["attached"])
        self.assertEqual(Path(self.w.dialog_dir), folder)            # browsed into the resume folder
        self.assertEqual(self.w.open_clicks, 2)                      # Open: folder, then the file
        self.assertIn((DIALOG, 940, 715), self.w.clicks)             # the Open button itself was clicked
        self.assertTrue((folder / "Jane_Doe_Resume.pdf").is_file())
        self.assertFalse(any(k == "attach_button" for k, _ in events))   # no outlines on the job page
        copy_evt = [d for k, d in events if k == "copy_button"]
        self.assertEqual(copy_evt[0]["rect"], (COPY_POS[0], COPY_POS[1], 22, 22))

    def test_waits_for_basic_button(self):
        self.w.gen_frames = 40                           # long answer: stop button for a while
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertLessEqual(self.w.gen_frames, 0)       # copy happened only after generation ended
        done = [d for k, d in events if k == "step" and d["key"] == "wait_done" and d["status"] == "done"][0]
        self.assertIn("back to basic", done["detail"])

    def test_text_answer_selected_with_the_mouse(self):
        """No Copy code button (the JSON is plain text): go to the bottom, select the answer by dragging up -
        a selection that only reaches the middle of the JSON is refused, a longer one is taken."""
        self.copy_tpl = None
        self.w.text_answer = True
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(result["json_text"], ANSWER)
        self.assertEqual(self.w.drags, 2)
        self.assertGreater(self.w.gpt_scrolls, 0)                       # went to the bottom first

    def test_only_the_newest_answer(self):
        """The Copy button on screen belongs to the previous job's answer (the JSON of the last run): refused;
        the newest answer is selected with the mouse - and of everything selected, only ITS JSON is taken."""
        old = ANSWER.replace("Livefront", "Old Company")
        R.LAST_RESUME.write_text(old, encoding="utf-8")         # the previous run's resume JSON
        self.w.old_copy = old
        self.w.text_answer = True
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(result["json_text"], ANSWER)
        self.assertEqual(self.w.copy_clicks, 1)
        self.assertEqual(self.w.drags, 2)
        logs = [d["msg"] for k, d in events if k == "log"]
        self.assertTrue(any("EARLIER answer" in m for m in logs), logs)

    def test_form_only_through_the_extension(self):
        """No Chrome extension: the form is NOT read from the screen - the run stops and says how to fix it."""
        self.profile = parse_profile("Name: Jane Doe\nCountry: United States\n")
        result, events = self.run_it(form_ext_only=True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("Autobid Fill Chrome extension", result["error"])
        self.assertEqual(self.w.form_reads, 0)                         # the Windows UI tree was not read
        self.assertEqual(self.w.form_values, {})                       # nothing typed through the screen

    def test_copy_shortcut_fallback(self):
        self.copy_tpl = None
        result, _ = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.copy_clicks, 0)
        self.assertEqual(result["json_text"], ANSWER)

    def test_attach_button_not_found_user_clicks(self):
        self.w.page_has_button = False                  # not found: you click it yourself when asked
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertTrue(any(k == "need_user" for k, _ in events))
        self.assertEqual(self.w.uploaded, "Jane_Doe_Resume.pdf")

    def test_no_file_window(self):
        self.w.attach_works = False
        result, _ = self.run_it()
        self.assertIn("No file window was detected", result["error"])

    def test_upload_not_shown(self):
        w = self.w
        orig = w.dialog_open_clicked
        def ignored():                                    # the file window closes but the site ignores the file
            if (Path(w.dialog_dir or ".") / w.dialog_text).is_file():
                w.dialog = False
                return
            orig()
        w.dialog_open_clicked = ignored
        result, _ = self.run_it(verify_timeout=2)
        self.assertIn("Could not see Jane_Doe_Resume.pdf", result["error"])

    def find_only(self, **kw):
        s = Settings(action_delay=0, poll_interval=0.01, form_ext_only=False, **kw)
        events = []
        R.Runner(s, W.WindowInfo(1, "Job"), None, TPL, lambda k, **d: events.append((k, d)), threading.Event(),
                 start_at="jd_back", dry_run=True, debug_root=str(Path(self.tmp.name) / "debug")).run()
        return [d for k, d in events if k == "done"][0]["result"], events

    def test_find_only_outlines_without_clicking(self):
        result, events = self.find_only()
        self.assertEqual(result["status"], "diagnosed", result["error"])
        self.assertTrue(result["found_button"])
        self.assertFalse(self.w.dialog)                              # nothing was clicked
        self.assertEqual([c for c in self.w.clicks if c[0] == 1], [])
        self.assertFalse(any(k == "attach_button" for k, _ in events))   # found, but no outline
        self.assertTrue(any(k == "ocr_text" and d["found"] for k, d in events))
        pics = sorted(Path(result["debug_dir"]).glob("screen_*.png"))
        self.assertGreaterEqual(len(pics), 2)                        # it scrolled and kept each screen

    def test_find_only_not_found(self):
        self.w.page_has_button = False
        result, events = self.find_only()
        self.assertEqual(result["status"], "failed")
        self.assertIn("No resume / CV button found", result["error"])
        self.assertTrue(any(k == "ocr_text" for k, _ in events))

    def test_main_run_without_click(self):
        result, _ = self.run_it(bid_attach=False)
        self.assertEqual(result["status"], "diagnosed", result["error"])
        self.assertTrue(result["files"])                             # PDFs still created
        self.assertFalse(self.w.uploaded)                           # but nothing attached

    def test_ignores_unrelated_dialog_already_open(self):
        self.w.other_dialogs = [7]                     # e.g. another program's dialog left open
        result, _ = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.uploaded, "Jane_Doe_Resume.pdf")

    def test_pick_prefers_dialog_owned_by_browser(self):
        self.assertEqual(W.pick_file_dialog([7, DIALOG], 1), DIALOG)

    def test_full_run_with_autofill(self):
        self.profile = PROFILE
        self.w.round_answers = {1: FORM_ANSWER}
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        v = self.w.form_values
        self.assertEqual(v[0], "Jane")                                  # profile
        self.assertNotIn(1, v)                                          # pre-filled email kept
        self.assertEqual(v[2], "Yes")                                   # profile -> exact option
        self.assertEqual(v[3], "LinkedIn")                              # ChatGPT
        self.assertEqual(v[4], "I build agent workflows in Python at Globex.")
        self.assertEqual(v[5], "Decline To Self Identify")              # EEO declined
        self.assertIs(v[6], True)                                       # required acknowledgement
        self.assertEqual(self.w.round, 1)                               # ONE extra ChatGPT message
        prompt = self.w.pasted                                          # the form prompt
        self.assertIn("filling in your own job application", prompt)
        self.assertNotIn('"How did you hear about us?"', prompt)       # LinkedIn by default: not asked
        self.assertEqual(v[3], "LinkedIn")
        self.assertIn('"Why do you want to work at Livefront?"', prompt)
        self.assertNotIn('"First Name *"', prompt)                      # answered by the profile: not asked
        rows = result["form"]
        self.assertFalse([r for r in rows if r["answer"] and "FAILED" in r["status"]])   # all filled
        self.assertEqual(result["json_text"], ANSWER)                   # resume JSON kept

    def test_autofill_only_without_chatgpt_answers_profile_fields(self):
        self.profile = PROFILE
        s = Settings(action_delay=0, poll_interval=0.01, form_ext_only=False, form_use_chatgpt=False)
        events = []
        R.Runner(s, W.WindowInfo(1, "Job"), None, TPL, lambda k, **d: events.append((k, d)), threading.Event(),
                 start_at="form_read", profile=PROFILE).run()
        result = [d for k, d in events if k == "done"][0]["result"]
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.form_values[0], "Jane")
        self.assertEqual(self.w.form_values[3], "LinkedIn")             # How did you hear: LinkedIn by default
        self.assertEqual(self.w.form_reads, 1)                          # read once: no separate re-check step

    def test_fixed_answers_never_forgotten(self):
        """"How did you hear" pre-filled with Indeed -> LinkedIn; the page ignores the first fill of it -> filled
        again after checking; an acknowledgement box that is NOT required is ticked; a learned (old) answer for
        the source question is ignored."""
        page = {"0": "Indeed", "1": False, "2": ""}
        fills = []

        class Hist:
            def lookup(self, site, kind, label):
                return {"good": "Indeed", "bad": [], "errors": []} if "hear" in label else None

            def bad(self, *a): pass
            def good(self, *a): pass
            def save_run(self, *a, **k): pass

        class FakeBridge:
            frames = {}

            def connected(self):
                return True

            def send(self, action, window_title="", target="", timeout=30, settle=2, expect=1, check=None, **kw):
                fields = [{"id": "0", "kind": "select", "question": "How did you hear about us?",
                           "options": ["Indeed", "LinkedIn", "Other"], "value": page["0"]},
                          {"id": "1", "kind": "checkbox", "question": "I confirm that I am authorized to work in the US",
                           "value": page["1"]},
                          {"id": "2", "kind": "radio", "question": "Are you Hispanic/Latino?",
                           "options": ["Yes", "No", "Decline To Self Identify"], "value": page["2"]}]
                if action == "ping":
                    return [{"token": "T", "result": {"ok": True}}]
                if action == "scan":
                    return [{"token": "T", "top": True, "result": {"fields": fields}}]
                if action == "fill":
                    fills.append(dict(kw["answers"]))
                    for k, v in kw["answers"].items():
                        if k == "0" and len(fills) == 1:
                            continue                     # the page ignored it the first time
                        page[k] = v
                    return [{"token": "T", "result": {"report": {k: "selected" for k in kw["answers"]}}}]
                if action == "submit":
                    return [{"token": "T", "result": {"submitted": False, "errors": [], "hasSubmit": False}}]
                return []
        s = Settings(action_delay=0, poll_interval=0.01, form_use_chatgpt=False, auto_submit=False)
        events = []
        R.Runner(s, W.WindowInfo(1, "Job"), None, TPL, lambda k, **d: events.append((k, d)), threading.Event(),
                 start_at="form_read", profile=PROFILE, bridge=FakeBridge(), history=Hist(), dry_run=True).run()
        result = [d for k, d in events if k == "done"][0]["result"]
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(page, {"0": "LinkedIn", "1": True, "2": "Yes"})
        self.assertEqual(len(fills), 2)                                  # filled, checked, filled again
        self.assertEqual(fills[1], {"0": "LinkedIn"})

    def test_form_read_from_screen_when_chrome_hides_it(self):
        from autobid2.form_vision import ScreenField
        R.form_uia.read_form = lambda hwnd, budget=25.0, read_dropdowns=True: []      # Chrome exposes nothing
        filled = {}

        def screen_fields(img, lines):            # two overlapping screens of the form
            top = [ScreenField("text", "First Name", (16, 127, 618, 169), True),
                   ScreenField("select", "Country", (16, 300, 153, 342), True)]
            bottom = [ScreenField("select", "Country", (16, 39, 153, 81), True),
                      ScreenField("textarea", "Why do you want to work at Livefront?", (16, 300, 618, 420))]
            for f in top + bottom:
                if f.label in filled:
                    f.value = filled[f.label]
                if f.label == "Country":
                    f.value = self.w.dd_selected
            self.w.dd_box = top[1].rect if self.w.offset == 0 else None
            return top if self.w.offset == 0 else bottom

        def fill(sf, value, origin, gui, paste):
            filled[sf.label] = value
            return "filled"
        R.form_vision.read_screen = screen_fields
        R.form_vision.fill = fill
        self.w.page_h = 1400
        prof = parse_profile("Name: Jane Doe\nCountry: United States\n")
        self.w.round_answers = {0: '{"answers": {"2": "Your agent work is exactly what I do."}}'}
        s = Settings(action_delay=0, poll_interval=0.01, form_ext_only=False, send_confirm_secs=0.5, send_ready_timeout=3,
                     answer_timeout=10, copy_timeout=0.3, paste_confirm_timeout=2)
        events = []
        R.Runner(s, W.WindowInfo(1, "Job"), W.WindowInfo(2, "ChatGPT"), TPL,
                 lambda k, **d: events.append((k, d)), threading.Event(), locks=self.locks,
                 copy_tpl=self.copy_tpl, start_at="form_read", profile=prof).run()
        result = [d for k, d in events if k == "done"][0]["result"]
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(filled, {"First Name": "Jane",
                                  "Why do you want to work at Livefront?": "Your agent work is exactly what I do."})
        self.assertEqual(self.w.dd_selected, "United States")           # chosen by CLICKING it in the list
        country = [r for r in result["form"] if r["question"] == "Country"][0]
        self.assertIn("from the list", country["status"])
        logs = [d["msg"] for k, d in events if k == "log"]
        self.assertIn("Dropdown “Country”: 30 options read", logs)    # the WHOLE list was read (scrolling)
        read = [d for k, d in events if k == "step" and d["key"] == "form_read" and d["status"] == "done"][0]
        self.assertIn("3 fields from the screen", read["detail"])       # Country seen twice, counted once
        self.assertFalse([r for r in result["form"] if "FAILED" in r["status"]])        # all filled

    def test_required_questions_always_answered(self):
        self.profile = parse_profile("Name: Jane Doe\n")                  # nothing about the rest
        s = Settings(action_delay=0, poll_interval=0.01, form_ext_only=False, form_use_chatgpt=False)
        events = []
        R.Runner(s, W.WindowInfo(1, "Job"), None, TPL, lambda k, **d: events.append((k, d)), threading.Event(),
                 start_at="form_read", profile=self.profile).run()
        v = self.w.form_values
        self.assertIn(2, v)                                              # required radio: answered
        self.assertIs(v[6], True)                                        # required checkbox: ticked
        self.assertEqual(v[3], "LinkedIn")                               # How did you hear: LinkedIn by default
        self.assertNotIn(4, v)

    def test_extension_mode(self):
        import datetime as dt
        from autobid2.mail import Mail

        class FakeMailbox:
            name = "fake"
            calls = 0

            def messages(self, folder="inbox", top=25):
                FakeMailbox.calls += 1
                if folder == "inbox" or FakeMailbox.calls < 3:             # arrives on the 2nd check
                    return []
                return [Mail("Junk", "Greenhouse", "no-reply@greenhouse-mail.io", "Security code for your application",
                             dt.datetime.now(dt.timezone.utc), "", "Copy this code into the security code field:\n\nHk7pQ2xa")]

        """With the Autobid Fill extension connected: no screen scrolling, no file window - and ChatGPT is driven
        by the extension too (no click, no paste, no screenshot in the ChatGPT window)."""
        page = {"0": "", "1": "", "2": "", "3": [], "4": False, "5": ""}
        sent = []
        gpt = {"answers": 1, "users": 1, "typed": 0, "last": '{"name": "OLD"}', "prompts": [], "lastUser": "old",
               "queue": [ANSWER, '{"answers": {"3": ["Python"]}}']}

        class FakeBridge:
            def connected(self):
                return True

            frames = {}

            def send(self, action, window_title="", target="", timeout=30, settle=2, expect=1, check=None, **kw):
                sent.append((action, target, kw))
                if action == "site":                     # a plain job site: no account needed
                    return [{"token": "t1", "result": {"site": "", "stage": "form"}}]
                fields = [{"id": "0", "kind": "text", "question": "First Name", "required": True, "value": page["0"]},
                          {"id": "1", "kind": "select", "question": "Country", "required": True,
                           "options": ["Canada", "United States"], "value": page["1"]},
                          {"id": "2", "kind": "radio", "question": "Are you legally authorized to work in the US?",
                           "required": True, "options": ["Yes", "No"], "value": page["2"]},
                          {"id": "3", "kind": "checkbox_group", "question": "Languages",
                           "options": ["Python", "Go"], "value": page["3"]},
                          {"id": "4", "kind": "checkbox", "question": "I acknowledge the privacy policy",
                           "required": True, "value": page["4"]},
                          {"id": "5", "kind": "text", "question": "Security code", "required": True, "value": page["5"]}]
                if action == "scan":
                    return [{"token": "T", "top": False, "result": {"fields": fields, "hasResumeInput": True}}]
                if action == "fill":
                    page.update(kw["answers"])
                    return [{"token": "T", "result": {"report": {k: "typed" for k in kw["answers"]}}}]
                if action == "attach":
                    return [{"token": "T", "result": {"attached": True, "shown": True}}]
                if action == "ping":
                    return [{"token": "T", "result": {"ok": True}}]
                if action == "pagetext":
                    return [{"token": "T", "result": {"text": PAGE}}]
                if action == "gpt":
                    op = kw["op"]
                    if op == "put":
                        gpt["typed"] = len(kw["text"])
                        gpt["prompts"].append(kw["text"])
                        return [{"token": "G", "result": {"typed": gpt["typed"]}}]
                    if op == "send":                     # a long chat: the message count does NOT go up
                        gpt["lastUser"] = gpt["prompts"][-1][:60]
                        gpt["last"], gpt["typed"] = gpt["queue"].pop(0), 0
                        return [{"token": "G", "result": {"sent": True}}]
                    st = {"ok": True, "answers": gpt["answers"], "users": gpt["users"], "typed": gpt["typed"],
                          "canSend": gpt["typed"] > 0, "generating": False, "answerChars": len(gpt["last"]),
                          "afterUser": True, "lastUser": gpt["lastUser"], "lastId": str(len(gpt["prompts"]))}
                    if op == "answer":
                        st.update(text=gpt["last"], code=[])
                    return [{"token": "G", "result": st}]
                return []

        self.profile = parse_profile("Name: Jane Doe\nCountry: United States\nAuthorized to work in the US: Yes\n")
        self.w.round_answers = {1: '{"answers": {"3": ["Python"]}}'}
        opts = dict(blake_dir=str(self.blake), blake_output_root=str(self.out), action_delay=0, copy_timeout=0.3,
                    paste_confirm_timeout=2, poll_interval=0.01, send_confirm_secs=0.5, send_ready_timeout=3,
                    answer_timeout=10, bid_attach=True)
        events = []
        R.Runner(Settings(**opts), W.WindowInfo(1, "Job"), W.WindowInfo(2, "ChatGPT"), TPL,
                 lambda k, **d: events.append((k, d)), threading.Event(), locks=self.locks, copy_tpl=self.copy_tpl,
                 profile=self.profile, bridge=FakeBridge(), mailbox=FakeMailbox()).run()
        result = [d for k, d in events if k == "done"][0]["result"]
        self.assertEqual(result["status"], "success", result["error"])
        self.assertTrue(result["attached"])
        self.assertEqual(page.pop("5"), "Hk7pQ2xa")                              # code from the Junk folder
        attach = [kw for a, t, kw in sent if a == "attach"][0]
        self.assertEqual(attach["name"], "Jane_Doe_Resume.pdf")                  # the PDF itself was sent
        # every question is answered: optional "Languages" too (ChatGPT, not in the profile)
        self.assertEqual(page, {"0": "Jane", "1": "United States", "2": "Yes", "3": ["Python"], "4": True})
        self.assertEqual(self.w.offset, 0)                                        # no screen scrolling
        self.assertFalse(self.w.dialog)                                           # no Windows file window
        self.assertFalse([r for r in result["form"] if "FAILED" in r["status"]])        # all filled
        read = [d for k, d in events if k == "step" and d["key"] == "form_read" and d["status"] == "done"][0]
        self.assertIn("inside an embedded frame", read["detail"])
        # ChatGPT through the extension: the resume JSON and the form answers, no mouse in the ChatGPT window
        self.assertTrue(gpt["prompts"][0].startswith("PROMPT FOR JANE"))
        self.assertIn("Languages", gpt["prompts"][1])
        self.assertEqual(result["json_text"], ANSWER)
        self.assertEqual([c for c in self.w.clicks if c[0] == 2], [])
        self.assertEqual((self.w.send_clicks, self.w.copy_clicks, self.w.drags), (0, 0, 0))

    def test_no_profile_skips_form(self):
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.form_values, {})

    def test_file_window_without_classic_box(self):
        self.w.classic_dialog = False                 # fallback: type the full path, then Enter
        result, _ = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.uploaded, "Jane_Doe_Resume.pdf")

    def test_attach_only(self):
        pdf = Path(self.tmp.name) / "My_Resume.pdf"
        pdf.write_text("pdf")
        s = Settings(action_delay=0, poll_interval=0.01, form_ext_only=False, dialog_timeout=2, verify_timeout=4, bid_attach=True)
        events = []
        R.Runner(s, W.WindowInfo(1, "Job"), None, TPL, lambda k, **d: events.append((k, d)), threading.Event(),
                 start_at="jd_back", upload_file=str(pdf)).run()
        result = [d for k, d in events if k == "done"][0]["result"]
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.uploaded, "My_Resume.pdf")
        self.assertFalse(any(k == (2, "ctrl+v") for k in self.w.keys))     # ChatGPT untouched

    def test_without_ocr_uses_page_names(self):
        R.ocr.available = lambda: False
        R.uia.available = lambda: True
        # accessibility nodes with on-screen rects: the resume Attach becomes visible after scrolling
        def nodes(hwnd, budget=12.0):
            y = CONTENT_TOP + RESUME_ROW_Y - self.w.offset
            out = [Node("TextControl", "Resume/CV *", (100, y - 60, 200, y - 40)),
                   Node("ButtonControl", "Attach", (100, y, 160, y + 18))]
            if self.w.uploaded:
                out.append(Node("TextControl", self.w.uploaded, (100, y + 30, 300, y + 48)))
            return out
        R.uia.page_nodes = nodes
        result, _ = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertTrue(result["attached"])

    def test_json_missing_blake_fields(self):
        global ANSWER
        saved, ANSWER = ANSWER, '{"name": "Jane Doe"}'
        try:
            result, _ = self.run_it()
        finally:
            ANSWER = saved
        self.assertIn("target_company", result["error"])

    def test_not_locked(self):
        self.locks = {}
        result, _ = self.run_it()
        self.assertIn("not locked", result["error"])

    def test_send_retried(self):
        self.w.ignore_clicks = 2
        result, events = self.run_it()
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(self.w.send_clicks, 3)
        send = [d for k, d in events if k == "step" and d["key"] == "send" and d["status"] == "done"][0]
        self.assertIn("attempt 3", send["detail"])

    def test_never_enabled(self):
        self.w.upload_frames = 10 ** 6                   # stays grey (upload never finishes)
        result, _ = self.run_it()
        self.assertIn("did not become enabled", result["error"])
        self.assertEqual(self.w.send_clicks, 0)

    def test_address_bar_only(self):
        self.w.hotkey = lambda *k: (setattr(self.w, "clipboard", "https://www.linkedin.com/jobs/view/123")
                                    if k == ("ctrl", "c") else None)
        fake_gui.hotkey = self.w.hotkey
        result, _ = self.run_it()
        self.assertIn("address bar", result["error"])

    def test_no_active_profile(self):
        (self.blake / ".blake_state.json").write_text('{"profile_id": "Nobody"}')
        result, _ = self.run_it()
        self.assertIn("No active profile", result["error"])

    def test_without_blake_presses_keys(self):
        self.w.hotkey = lambda *k: (self.w.keys.append((self.w.focused, "+".join(k))),
                                    setattr(self.w, "clipboard", PAGE) if k == ("ctrl", "c") and self.w.focused == 1 else None)
        fake_gui.hotkey = self.w.hotkey
        result, _ = self.run_it(blake_mode=False)
        self.assertIn((2, "alt+q"), self.w.keys)
        self.assertNotIn("Similar jobs", self.w.clipboard)

    def test_paste_not_visible(self):
        self.w.in_box = False
        fake_gui.click = lambda x, y: None           # click misses: paste never lands
        result, _ = self.run_it()
        self.assertIn("Nothing appeared", result["error"])


if __name__ == "__main__":
    unittest.main()
