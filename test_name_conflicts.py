"""-w 1 deletes an existing image of the same name only when converting: rename mode and the no-input help must not."""
import subprocess
import sys
import tempfile
from pathlib import Path

binary = Path(sys.argv[1]).resolve()
source = Path(__file__).parent / 'dcm_qa_rgb/In/rle'
failed = 0
with tempfile.TemporaryDirectory(prefix='name-conflicts-') as tmp:
    tmp = Path(tmp)
    # rename: the target stem matches an unrelated NIfTI pair
    out = tmp / 'rename'
    out.mkdir()
    for ext in ('.nii', '.json'):
        (out / f'rle{ext}').write_text('keep')
    subprocess.run([binary, '-r', 'y', '-w', '1', '-f', '%p', '-o', out, source], capture_output=True)
    if not all((out / f'rle{ext}').exists() for ext in ('.nii', '.json')):
        print('FAIL: -r y -w 1 deleted rle.nii/rle.json')
        failed += 1
    # help: the example name must not touch the working directory
    wd = tmp / 'wd'
    wd.mkdir()
    for ext in ('.nii', '.json'):
        (wd / f'foo{ext}').write_text('keep')
    subprocess.run([binary, '-w', '1', '-f', 'foo'], cwd=wd, capture_output=True)
    subprocess.run([binary, '-f', 'sub/%p'], cwd=wd, capture_output=True)
    if sorted(p.name for p in wd.iterdir()) != ['foo.json', 'foo.nii']:
        print(f'FAIL: help changed the working directory: {sorted(p.name for p in wd.iterdir())}')
        failed += 1
print('OK' if not failed else f'{failed} failure(s)')
sys.exit(1 if failed else 0)
