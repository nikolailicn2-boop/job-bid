"""Run with Python playwright and Chromium (CHROMIUM_PATH optional)."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

EXT = Path(__file__).resolve().parents[2] / 'chrome_extension'

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH', '/usr/bin/chromium'), args=['--no-sandbox'])
    page = browser.new_page()
    for available in ('LinkedIn', 'Other'):
        page.set_content('''<div data-automation-id="formField-source"><label for="src">How did you hear about us?</label><div data-automation-id="multiselectInputContainer"><input id="src" data-autobid-id="src" data-uxi-widget-type="selectinput"></div></div>''')
        page.evaluate('''available => {window.terms=[]; const i=document.querySelector('input'); i.addEventListener('keydown', e=>{if(e.key==='Enter'){window.terms.push(i.value);if(i.value===available){const s=document.createElement('div');s.dataset.automationId='selectedItem';s.textContent=available;i.before(s);i.value='';}}});}''', available)
        page.add_script_tag(path=str(EXT/'form_core.js'))
        result=page.evaluate('''async () => {const r=await AutobidForm.fillField('src','LinkedIn || Other');return {r, terms:window.terms,selected:document.querySelector('[data-automation-id="selectedItem"]').textContent};}''')
        assert result['selected']==available, result
        assert result['terms'][0]=='LinkedIn', result
        if available=='Other': assert 'Other' in result['terms'], result
        print('PASS Workday source:', available, result['terms'])
    for html, expected in [('<button>Attach</button>',True),('<div>Cover Letter<button>Attach</button></div>',False),('<button>Attach</button><button>Attach</button>',False),('<div>Resume<button>Attach</button></div><div>Cover Letter<button>Attach</button></div>',True)]:
        page.set_content(html)
        page.add_script_tag(path=str(EXT/'form_core.js'))
        assert page.evaluate('!!AutobidForm.findAttachButton()') == expected, html
    print('PASS DOM attachment detection (4 cases)')
    browser.close()
