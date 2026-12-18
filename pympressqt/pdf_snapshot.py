# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build private rendering snapshots and write explicit edits to the original PDF data.

This is the only adapter that needs pikepdf. No native PDF objects leave it.
The snapshot is for display, never for redaction, saving or redistribution.
"""

from hashlib import sha256
from io import BytesIO
import math
import os
from pathlib import Path, PureWindowsPath
import tempfile
import zlib
from urllib.parse import urlsplit

import pikepdf as pdf

from pympressqt.files import file_stamp, open_pdf


# Filter speaker comments, not other markup such as ink or shapes.
PRIVATE_ANNOTATIONS = frozenset({'/Text', '/FreeText', '/Popup'})


def _target(document, pages, destination, action):
    """Keep only local page jumps, navigation commands and explicit web links."""
    if destination is not None:
        dest = pdf.OutlineItem('', destination).resolved_destination(document)
    elif action is not None:
        action = pdf.Action.from_dictionary(action)
        if isinstance(action, pdf.GoToAction):
            dest = action.resolve_destination(document)
        elif isinstance(action, pdf.NamedAction):
            return 'named', str(action.obj.get('/N', '')).lstrip('/')
        elif isinstance(action, pdf.URIAction):
            url = str(action.obj.get('/URI', ''))
            parts = urlsplit(url)
            if (parts.scheme in ('http', 'https') and parts.hostname and parts.username is None and
                    not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url) and '\\' not in url):
                return 'url', url
            return None
        else:
            return None
    else:
        return None
    if dest is not None and isinstance(dest.page, pdf.Dictionary):
        # Most decks never refer to a destination page. Build the reverse
        # index only for the first internal jump, then share it with bookmarks.
        if not pages:
            pages.update((page.objgen, n) for n, page in enumerate(document.pages))
        index = pages.get(dest.page.objgen)
        if index is not None:
            return 'page', index
    return None


def _rectangle(page, rect):
    """PDF bottom-left coordinates to top-left fractions of the rotated crop box."""
    left, bottom, right, top = map(float, page.cropbox)
    x1, y1, x2, y2 = map(float, rect)
    if not all(math.isfinite(n) for n in (left, bottom, right, top, x1, y1, x2, y2)):
        raise ValueError('Invalid link rectangle')
    if right <= left or top <= bottom:
        raise ValueError('Invalid crop box')

    def point(x, y):
        x, y = (x - left) / (right - left), (top - y) / (top - bottom)
        for _ in range((page.rotation % 360) // 90):
            x, y = 1 - y, x
        return x, y

    x1, y1 = point(x1, y1)
    x2, y2 = point(x2, y2)
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


# A broken optional destination must not prevent stripping the other annotations.
_BAD_LINK = (pdf.PikepdfError, ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError)


def _bookmarks(document, pages):
    def visit(items, depth):
        for item in items:
            try:
                target = _target(document, pages, item.destination, item.action)
            except _BAD_LINK:
                target = None
            children = list(visit(item.children, depth + 1))
            if target and target[0] == 'page':
                yield item.title, target[1], depth
            elif children:
                yield item.title, children[0][1], depth
            yield from children

    try:
        return list(visit(document.open_outline(max_depth=32).root, 0))
    except _BAD_LINK:
        return []


def _comment(annot):
    if isinstance(annot, pdf.Dictionary) and str(annot.get('/Subtype', '')) in PRIVATE_ANNOTATIONS:
        return str(annot.get('/Contents', '')).strip()
    return ''


_AUDIO = {'.mp3', '.m4a', '.wav', '.aac', '.ogg', '.opus', '.flac', '.wma'}
_VIDEO = {'.mp4', '.m4v', '.mov', '.webm', '.mkv', '.avi', '.mpg', '.mpeg', '.wmv', '.ogv'}
_MEDIA = _AUDIO | _VIDEO | {'.gif'}
_MAX_MEDIA_BYTES = 1024 ** 3
_MIME = {'video/mp4': '.mp4', 'video/quicktime': '.mov', 'video/webm': '.webm', 'video/mpeg': '.mpeg',
         'audio/mpeg': '.mp3', 'audio/mp4': '.m4a', 'audio/wav': '.wav', 'audio/ogg': '.ogg', 'image/gif': '.gif'}


def _movie_time(value):
    # Only explicit timescales can be converted without parsing the container.
    if not isinstance(value, pdf.Array) or len(value) != 2 or int(value[1]) <= 0:
        return 0
    if isinstance(value[0], pdf.String) and len(bytes(value[0])) > 8:
        return 0
    ticks = int.from_bytes(bytes(value[0]), 'big') if isinstance(value[0], pdf.String) else int(value[0])
    return max(0, min(2**31 - 1, ticks * 1000 // int(value[1])))


def _sound(stream, options):
    # A missing container suffix denotes raw PDF PCM, including /AA actions.
    if isinstance(stream, pdf.Stream) and '/F' not in stream:
        return stream, None, options


def _screen_action(annot, options):
    """Keep the click target. Only its own page-open/visible actions may start it."""
    primary = annot.get('/A')
    additional = annot.get('/AA')
    if not isinstance(additional, pdf.Dictionary):
        return primary
    fallback = primary
    for event in ('/PO', '/PV'):
        action = additional.get(event)
        if not isinstance(action, pdf.Dictionary):
            continue
        if fallback is None:
            fallback = action  # A rendition not eligible for autoplay can still be clicked.
        if '/JS' in action:
            continue
        if primary is not None and (not action.is_indirect or action.objgen != getattr(primary, 'objgen', None)):
            continue  # A different action must never turn a click into autoplay.
        if action.get('/S') == pdf.Name.Rendition:
            target = action.get('/AN')
            if action.get('/OP') != 0 or (target is not None and getattr(target, 'objgen', None) != annot.objgen):
                continue
        elif action.get('/S') != pdf.Name.Sound:
            continue
        options['trigger'] = event[1:]
        return action
    return fallback


def _media(annot):
    """Return a file spec/stream and playback hints, without reading the payload."""
    if int(annot.get('/F', 0)) & (2 | 32):  # Hidden or NoView
        return None
    subtype = str(annot.Subtype)
    mime = ''
    options = dict(loops=1, start=0, duration=0)
    if subtype == '/Movie':
        spec = annot.Movie.F
        activation = annot.get('/A')
        if isinstance(activation, pdf.Dictionary):
            if activation.get('/Mode') == pdf.Name.Repeat:
                options['loops'] = -1
            options['start'] = _movie_time(activation.get('/Start'))
            options['duration'] = _movie_time(activation.get('/Duration'))
    elif subtype == '/RichMedia':
        # Only direct video/audio instances. Never run an embedded Flash player.
        spec = next((instance.Asset for config in annot.RichMediaContent.Configurations
                     if str(config.get('/Subtype', '')) in ('/Video', '/Sound')
                     for instance in config.Instances if '/Asset' in instance), None)
    elif subtype == '/Sound':
        return _sound(annot.Sound, options)
    else:
        action = _screen_action(annot, options) if subtype == '/Screen' else annot.get('/A')
        if not isinstance(action, pdf.Dictionary):
            return None
        if action.get('/S') == pdf.Name.Sound:
            options['loops'] = -1 if action.get('/Repeat', False) else 1
            return _sound(action.Sound, options)
        if action.get('/S') != pdf.Name.Rendition or int(action.get('/OP', 0)) not in (0, 4):
            return None
        rendition = action.R
        clip = rendition.C
        spec = clip.D
        mime = str(clip.get('/CT', '')).lower().split(';')[0]
        params = rendition.get('/P', {})
        count = int(params.get('/MH', {}).get('/RC', params.get('/BE', {}).get('/RC', 1)))
        options['loops'] = -1 if count == 0 else max(1, min(count, 2**31 - 1))

    if isinstance(spec, pdf.Dictionary):
        if '/FS' in spec:
            return None
        name = str(spec.get('/UF', spec.get('/F', '')))
        streams = spec.get('/EF', {})
        embedded = streams.get('/UF', streams.get('/F'))
    elif isinstance(spec, pdf.String):
        name, embedded = str(spec), None
    else:
        return None
    path = PureWindowsPath(name)
    suffix = path.suffix.lower()
    if isinstance(embedded, pdf.Stream):
        if '/F' in embedded:
            return None
        if not mime:
            mime = str(embedded.get('/Subtype', '')).lstrip('/').lower()
        if suffix not in _MEDIA:
            suffix = _MIME.get(mime)
        if suffix in _MEDIA:
            return embedded, suffix, options
    elif (embedded is None and suffix in _MEDIA and not path.anchor and '..' not in path.parts and
          ':' not in name and '\x00' not in name and all(part == part.rstrip('. ') for part in path.parts)):
        return Path(*path.parts), suffix, options
    return None


def _media_chunks(stream, cancelled):
    """Bound the decoded output before allocating it, even for a tiny Flate stream."""
    filters = stream.get('/Filter')
    if isinstance(filters, pdf.Array):
        filters = list(filters)
    else:
        filters = [] if filters is None else [filters]
    if filters not in ([], [pdf.Name.FlateDecode]) or stream.get('/DecodeParms'):
        raise ValueError('Unsupported media filter')
    if int(stream.Length) > _MAX_MEDIA_BYTES:
        raise ValueError('Embedded media too large')
    data = memoryview(stream.get_raw_stream_buffer())
    chunk_size = 1024 * 1024
    decoder = zlib.decompressobj() if filters else None
    total = 0
    for offset in range(0, len(data), chunk_size):
        block = data[offset:offset + chunk_size]
        while block:
            if cancelled.exists():
                raise InterruptedError('Media cancelled')
            chunk = decoder.decompress(block, chunk_size) if decoder else block
            total += len(chunk)
            if total > _MAX_MEDIA_BYTES:
                raise ValueError('Embedded media too large')
            if chunk:
                yield chunk
            block = decoder.unconsumed_tail if decoder else None
    if not total or (decoder and not decoder.eof):
        raise ValueError('Incomplete media stream')


def _write_sound(stream, chunks, file):
    """Convert the standard PDF big-endian PCM sound stream to a WAV file."""
    import wave

    bits, channels = int(stream.get('/B', 8)), int(stream.get('/C', 1))
    rate, encoding = round(float(stream.R)), str(stream.get('/E', '/Raw'))
    if (bits not in (8, 16) or channels not in (1, 2) or not 1 <= rate <= 384000 or
            encoding not in ('/Raw', '/Signed') or '/F' in stream):
        raise ValueError('Unsupported PDF sound format')
    flip_sign = bytes(range(128, 256)) + bytes(range(128))
    with wave.open(file, 'wb') as output:
        output.setparams((channels, bits // 8, rate, 0, 'NONE', ''))
        remainder = b''
        block_size = channels * bits // 8
        for chunk in chunks:
            data = bytearray(remainder)
            data.extend(chunk)
            size = len(data) // block_size * block_size
            remainder = data[size:]
            del data[size:]
            if bits == 16:
                data[::2], data[1::2] = data[1::2], data[::2]
                if encoding == '/Raw':
                    data[1::2] = data[1::2].translate(flip_sign)
            elif encoding == '/Signed':
                data = data.translate(flip_sign)
            output.writeframesraw(data)
        if remainder:
            raise ValueError('Truncated sound sample')


def extract_media(data, page, ordinal, directory, source):
    """Resolve only a requested clip from the worker's immutable original."""
    cancelled = Path(directory) / 'cancel'
    if cancelled.exists():
        return ''
    with pdf.open(BytesIO(data)) as document:
        annot = document.pages[page].Annots[ordinal]
        clip = _media(annot)
        if clip is None:
            raise ValueError('Missing or unsupported media')
        payload, suffix, _ = clip
        if isinstance(payload, Path):
            root = Path(source).resolve().parent
            path = (root / payload).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in _MEDIA:
                raise ValueError('Media must be local to the presentation')
        else:
            path = Path(directory) / ('clip' + (suffix or '.wav'))
            chunks = _media_chunks(payload, cancelled)
            with path.open('xb') as output:
                if suffix is None:
                    _write_sound(payload, chunks, output)
                else:
                    output.writelines(chunks)
        return str(path)


def prepare_pdf(data):
    """Extract presenter-only information and remove text annotations before rendering.

    Reuse the original bytes when no edits or parser repairs were necessary.
    If filtering fails, propagate the error instead of rendering unfiltered input.
    """
    comments, links, media = {}, {}, {}
    with pdf.open(BytesIO(data)) as document:
        if document.is_encrypted:
            raise ValueError('Encrypted PDF')
        count = len(document.pages)
        pages = {}
        outline = _bookmarks(document, pages) if '/Outlines' in document.Root else []
        changed = False
        for n, page in enumerate(document.pages):
            annotations = page.get('/Annots')
            if annotations is None:
                continue
            if not isinstance(annotations, pdf.Array):
                raise ValueError('Invalid annotation array')
            visible = []
            for ordinal, annot in enumerate(annotations):
                if annot is None:
                    continue
                if not isinstance(annot, pdf.Dictionary):
                    raise ValueError('Invalid PDF annotation')
                subtype = str(annot.get('/Subtype', ''))
                if subtype in PRIVATE_ANNOTATIONS:
                    content = _comment(annot)
                    if content:
                        comments.setdefault(n, []).append(content)
                    continue
                visible.append(annot)
                if subtype in ('/Movie', '/Screen', '/RichMedia', '/Sound', '/Link'):
                    try:
                        clip = _media(annot)
                        if clip:
                            payload, suffix, options = clip
                            if suffix == '.gif':
                                options['animation'] = True
                            if isinstance(payload, Path):
                                options.pop('trigger', None)  # Linked files always require a click.
                            rect = _rectangle(page, annot.Rect)
                            media.setdefault(n, []).append(dict(
                                rect=rect, ordinal=ordinal, audio=suffix is None or suffix in _AUDIO,
                                embedded=isinstance(payload, pdf.Stream), **options))
                            continue
                    except _BAD_LINK:
                        pass
                if subtype == '/Link':
                    try:
                        target = _target(document, pages, annot.get('/Dest'), annot.get('/A'))
                        if target:
                            rect = _rectangle(page, annot.Rect)
                            links.setdefault(n, []).append((rect, *target))
                    except _BAD_LINK:
                        continue
            if len(visible) != len(annotations):
                page.obj.Annots = pdf.Array(visible)
                changed = True
        # qpdf can repair malformed page trees or remove an invalid /Annots
        # before we see it. Render that repaired version, never the ambiguous input.
        if changed or document.get_warnings():
            snapshot = BytesIO()
            document.save(snapshot, fix_metadata_version=False)
            data = snapshot.getvalue()
    metadata = dict(comments=comments, links=links, outline=outline, count=count)
    if media:
        metadata['media'] = media
    return data, metadata


class SaveConflict(Exception):
    """The destination changed after the presenter read or selected it."""


class UnsafeEdit(ValueError):
    """The PDF or an annotation cannot safely be rewritten."""


def _rewrite_page(document, page, rows):
    """Edit only the requested comments. Keep graphical annotations and empty icons."""
    annotations = page.get('/Annots', pdf.Array())
    if not isinstance(annotations, pdf.Array) or any(not isinstance(a, pdf.Dictionary) for a in annotations):
        raise UnsafeEdit('Malformed annotations')
    existing = list(annotations)
    comments = [a for a in existing if _comment(a)]
    keep = {index: text for index, text in rows if index is not None}
    if keep.keys() - set(range(len(comments))):
        raise ValueError('Unknown annotation')
    removed = set()
    for index, annot in enumerate(comments):
        text = keep.get(index)
        if _comment(annot) == text:
            continue
        parent = annot.get('/Parent') if annot.Subtype == pdf.Name.Popup else None
        if any(item is not None and int(item.get('/F', 0)) & (64 | 128 | 512) for item in (annot, parent)):
            raise UnsafeEdit('Protected annotation')
        if text is None:
            removed.add(index)
            if parent is not None and '/Popup' in parent:
                if not annot.is_indirect or parent.Popup.objgen != annot.objgen:
                    raise UnsafeEdit('Inconsistent popup parent')
                del parent['/Popup']
        else:
            annot.Contents = pdf.String(text)
            # A stale rich-text value or FreeText appearance can hide the replacement.
            if '/RC' in annot:
                del annot['/RC']
            if annot.Subtype == pdf.Name.FreeText and '/AP' in annot:
                del annot['/AP']

    removed_ids = {comments[i].objgen for i in removed if comments[i].is_indirect}
    visible = []
    ordinal = 0
    for annot in existing:
        if _comment(annot):
            ordinal += 1
            if ordinal - 1 in removed:
                continue
        if removed_ids:
            reply = annot.get('/IRT')
            if reply is not None and reply.objgen in removed_ids:
                raise UnsafeEdit('Cannot remove a comment with replies')
            parent = annot.get('/Parent')
            if parent is not None and parent.objgen in removed_ids and annot.get('/Subtype') == pdf.Name.Popup:
                if _comment(annot) or int(annot.get('/F', 0)) & (64 | 128 | 512):
                    raise UnsafeEdit('Cannot orphan a popup with text or protection')
                continue
        visible.append(annot)

    # Preserve the original note icon placement, respecting non-zero crop box origins.
    left, bottom, right, top = map(float, page.cropbox)
    size = min(20, right - left, top - bottom)
    if not math.isfinite(size) or size <= 0:
        raise UnsafeEdit('Invalid crop box')
    position = len(keep)
    for index, text in rows:
        if index is None:
            y = max(bottom, top - size * (position + 1))
            visible.append(document.make_indirect(pdf.Dictionary(
                Type=pdf.Name.Annot, Subtype=pdf.Name.Text, Name=pdf.Name.Note,
                Rect=pdf.Array([right - size, y, right, y + size]), Contents=pdf.String(text))))
            position += 1
    page.obj.Annots = pdf.Array(visible)


def _digest(stream):
    digest = sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


def _verify_destination(path, revision, stamp):
    if path.is_symlink() or file_stamp(path) != stamp:
        raise SaveConflict()
    if revision is not None:
        if stamp is None:
            raise SaveConflict()
        with open_pdf(path) as source:
            digest = _digest(source)
        if digest != revision or file_stamp(path) != stamp:
            raise SaveConflict()


def _has_signature(obj):
    # document.objects enumerates indirect objects only. A signature dictionary
    # can also be embedded directly in a field. Never follow indirect cycles.
    if isinstance(obj, (pdf.Dictionary, pdf.Stream)):
        if obj.get('/Type') == pdf.Name.Sig or '/ByteRange' in obj:
            return True
        values = (value for _, value in obj.items())
    elif isinstance(obj, pdf.Array):
        values = obj
    else:
        return False
    return any(_has_signature(value) for value in values
               if isinstance(value, (pdf.Dictionary, pdf.Array)) and not value.is_indirect)


def save_pdf(original, changes, destination, revision, stamp):
    """Write the original plus edits, never the redacted rendering snapshot.

    revision is the last on-disk digest for in-place saves. For Save As, stamp
    identifies the destination explicitly approved in the native file dialog.
    """
    path = Path(destination)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Choose a regular file')
    changes = {int(page): rows for page, rows in changes.items()}
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.pdf', delete=False) as stream:
        temp = Path(stream.name)
    try:
        with pdf.open(BytesIO(original), attempt_recovery=False) as document:
            if document.is_encrypted or '/Perms' in document.Root or any(map(_has_signature, document.objects)):
                raise UnsafeEdit('Cannot rewrite a signed or encrypted PDF')
            count = len(document.pages)
            for page, rows in changes.items():
                if not 0 <= page < count:
                    raise ValueError('Invalid page')
                _rewrite_page(document, document.pages[page], rows)
            if document.get_warnings():
                raise UnsafeEdit('Cannot rewrite a repaired PDF')
            if changes:
                document.save(temp, fix_metadata_version=False)
            else:
                # Undo back to the source restores even its original PDF encoding.
                temp.write_bytes(original)
        with pdf.open(temp, attempt_recovery=False) as check:
            if len(check.pages) != count:
                raise ValueError('Invalid output page count')
            for page, rows in changes.items():
                actual = [_comment(a) for a in check.pages[page].get('/Annots', []) if _comment(a)]
                if actual != [text for _, text in rows]:
                    raise ValueError('Cannot verify saved comments')
        with temp.open('r+b') as stream:
            os.fsync(stream.fileno())
            digest = _digest(stream)
        if stamp is not None and os.name != 'nt' and path.exists():
            temp.chmod(path.stat().st_mode & 0o777)
        _verify_destination(path, revision, stamp)
        if stamp is None and os.name != 'nt':
            os.link(temp, path)
        elif stamp is None:
            temp.rename(path)
        else:
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    # On POSIX, removing the temporary hard link changes the saved file's ctime.
    return dict(revision=digest, stamp=file_stamp(path))
