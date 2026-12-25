"""JPEG lossless, JPEG 2000 and JPEG-LS frames whose DICOM Rows/Columns/BitsAllocated disagree with the codestream must fail cleanly, with no image output; so must JPEG 2000 with a missing tile. Needs pydicom >= 3 (generate_frames number_of_frames)."""
import subprocess
import sys
import tempfile
from pathlib import Path

import pydicom
from pydicom.encaps import encapsulate, generate_frames

binary = Path(sys.argv[1]).resolve()


def first_frame_only(d):
    # one codestream left, header still claims every frame: the decoder output cannot fill the image
    d.PixelData = encapsulate([next(generate_frames(d.PixelData, number_of_frames=int(d.NumberOfFrames)))], has_bot=False)


def mosaic_frames(d):
    # Siemens mosaic stored as 3 frames: each frame is demosaiced, so it no longer fits the per-frame slot
    frame = next(generate_frames(d.PixelData, number_of_frames=1))
    d.NumberOfFrames = 3
    d.PixelData = encapsulate([frame] * 3, has_bot=False)


def j2k_siz_wrap(d):
    # crafted codestream height: bytes-per-sample x width x height x components wraps a 32-bit int,
    # which overflowed imagetoimg's buffer; the size check now runs before the decode
    cs = bytearray(next(generate_frames(d.PixelData, number_of_frames=1)))
    i = cs.index(b'\xff\x51')  # image-size marker: Xsiz at +6, Ysiz at +10, Csiz at +38, first Ssiz at +40
    width, ncomp, bps = int.from_bytes(cs[i + 6:i + 10], 'big'), int.from_bytes(cs[i + 38:i + 40], 'big'), ((cs[i + 40] & 0x7F) + 8) // 8
    cs[i + 10:i + 14] = ((1 << 32) // (bps * width * ncomp) + 1).to_bytes(4, 'big')
    d.PixelData = encapsulate([bytes(cs)], has_bot=False)


def j2k_tile_missing(d):
    # one tile-part of a four-tile image dropped: OpenJPEG alone succeeds and leaves a gap
    d.PixelData = encapsulate([(root / 'wsi_frames/fixtures/j2k_tile_missing.j2k').read_bytes()], has_bot=False)
    d.Rows, d.Columns, d.BitsAllocated, d.BitsStored, d.HighBit, d.PixelRepresentation = 45, 67, 8, 8, 7, 0


root = Path(__file__).parent
cases = [
    # (name, source, edits, path exercised)
    ('c3_single_taller', 'dcm_qa_jpg/In/cid0/image.dcm', {'Rows': 33}, 'JPEG lossless single frame'),
    ('c3_single_same_bytes', 'dcm_qa_jpg/In/cid0/image.dcm', {'Rows': 16, 'Columns': 64}, 'JPEG lossless shape mismatch, equal byte count'),
    ('c3_single_8bit', 'dcm_qa_jpg/In/cid0/image.dcm', {'BitsAllocated': 8, 'BitsStored': 8, 'HighBit': 7}, 'JPEG lossless sample size'),
    ('c3_stack', 'dcm_qa_jpg/In/dcmtk_lossless_rgb/0001_1.3.12.2.1107.5.2.43.67093.2022071112123439621008676.dcm', {'Rows': 73}, 'JPEG lossless multi-frame, one item per frame'),
    ('c3_fragments', 'dcm_qa_jpg/In/dcmtk_fragments_fmap/0001_1.3.12.2.1107.5.2.43.67093.2022071112105821698004979.dcm', {'Rows': 65}, 'JPEG lossless multi-frame, several items per frame'),
    ('j2k_single', 'dcm_qa_ts/In/9.dcm', {'Rows': 385}, 'JPEG 2000 single frame'),
    ('j2k_frames', 'dcm_qa_enh_compressed/In/j2k/philips_asl.dcm', {'Rows': 81}, 'JPEG 2000 multi-frame loop'),
    ('j2k_siz_wrap', 'dcm_qa_ts/In/9.dcm', j2k_siz_wrap, 'JPEG 2000 codestream size wraps 32 bits, refused before decoding'),
    ('j2k_tile_missing', 'dcm_qa_ts/In/9.dcm', j2k_tile_missing, 'JPEG 2000 with a missing tile'),
    ('jls_single', 'dcm_qa_ts/In/8.dcm', {'Rows': 385}, 'JPEG-LS single frame'),
    ('jls_frames', 'dcm_qa_enh_compressed/In/jpegls/philips_asl.dcm', {'Rows': 81}, 'JPEG-LS multi-frame loop'),
    ('j2k_one_codestream', 'dcm_qa_enh_compressed/In/j2k/philips_asl.dcm', first_frame_only, 'JPEG 2000 multi-frame header, one codestream'),
    ('jls_one_codestream', 'dcm_qa_enh_compressed/In/jpegls/philips_asl.dcm', first_frame_only, 'JPEG-LS multi-frame header, one codestream'),
    ('jls_mosaic_frames', 'dcm_qa_ts/In/8.dcm', mosaic_frames, 'JPEG-LS mosaic split into frames'),
    ('b50_one_codestream', 'dcm_qa_jpg/In/dcmtk_baseline_fmap/0001_1.3.12.2.1107.5.2.43.67093.2022071112105821698004979.dcm', first_frame_only, 'baseline JPEG multi-frame header, one codestream'),
]
failed = 0
for name, source, edits, path in cases:
    for control in (True, False):
        with tempfile.TemporaryDirectory(prefix='jpeg-mismatch-') as tmp:
            indir, outdir = Path(tmp) / 'in', Path(tmp) / 'out'
            indir.mkdir()
            outdir.mkdir()
            d = pydicom.dcmread(root / source)
            if not control:
                if callable(edits):
                    edits(d)
                else:
                    for key, value in edits.items():
                        setattr(d, key, value)
            d.save_as(indir / 'image.dcm')
            run = subprocess.run([str(binary), '-z', 'n', '-o', str(outdir), str(indir)], capture_output=True, text=True)
            output = run.stdout + run.stderr
            images = list(outdir.glob('*.nii'))
            sidecars = list(outdir.glob('*.json'))
            if control:
                ok = run.returncode == 0 and len(images) > 0
            else:
                ok = run.returncode not in (0, -6, -11) and 'Sanitizer' not in output and not images and not sidecars and any(m in output for m in ('does not match DICOM', 'holds one frame', 'decodes to', 'missing tiles'))
            label = f"{name}{' (control)' if control else ''}"
            print(f"{'PASS' if ok else 'FAIL'}: {label}: {path}")
            if not ok:
                failed += 1
                print(f'  exit {run.returncode}; images {[p.name for p in images]}; sidecars {[p.name for p in sidecars]}\n  ' + output.strip().replace('\n', '\n  '))
sys.exit(1 if failed else 0)
