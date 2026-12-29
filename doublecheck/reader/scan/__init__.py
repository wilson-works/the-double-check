from __future__ import annotations


def _with_places(f, args, kwargs):
    res = f(*args, **kwargs)
    try:
        from doublecheck.reader.scan import places

        places.write_all(args[0] if args else kwargs["work"])
    except Exception:
        pass
    return res


def read_scans(*args, alone=False, **kwargs):
    from doublecheck.reader.scan.engine import read_scans as f

    if not alone:
        return _with_places(f, args, kwargs)
    from doublecheck.reader.scan import words

    res = _with_places(f, args, {**kwargs, "alone": True})
    words.compare(args[0] if args else kwargs["work"], res)
    return res


def apply_answers(*args, **kwargs):
    from doublecheck.reader.scan.engine import apply_answers as f

    return _with_places(f, args, kwargs)


__all__ = ["apply_answers", "read_scans"]
