# tests never write the real "last generated resume" next to main.py
import os as _os
import tempfile as _tf

_os.environ.setdefault("AUTOBID_LAST_RESUME", _os.path.join(_tf.mkdtemp(), "last_resume.json"))
