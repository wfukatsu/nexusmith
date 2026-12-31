"""Opt-in Google delivery with native layouts and private, resumable checkpoints."""

import hashlib
import os
import re
from dataclasses import asdict
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .brief import Problem, decode, digest, encoded, require, translate_failures
from .workspace import read_input_file

FOLDER = "application/vnd.google-apps.folder"
SLIDES = "application/vnd.google-apps.presentation"
TEMPLATE_FIELDS = "pageSize,layouts(objectId,layoutProperties),slides(objectId,slideProperties(layoutObjectId))"


def services():
    try:
        import google.auth
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise Problem("GOOGLE_DEPENDENCIES_REQUIRED") from exc
    try:
        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/drive"])
        return (build("slides", "v1", credentials=credentials, static_discovery=True),
                build("drive", "v3", credentials=credentials, static_discovery=True))
    except Exception as exc:
        raise Problem("GOOGLE_AUTHENTICATION_FAILED") from exc


def load_template(master, presentation):
    def points(size):
        require(size["unit"] in ("EMU", "PT"), "INCOMPATIBLE_MASTER")
        return size["magnitude"] / (12700 if size["unit"] == "EMU" else 1)
    size = presentation["pageSize"]
    width, height = points(size["width"]), points(size["height"])
    require(height > 0 and abs(width/height-16/9) < .001, "INCOMPATIBLE_MASTER")
    layouts = {entry["objectId"]: {"layoutId": entry["objectId"]} for entry in presentation["layouts"]}
    names = {item.get("layoutProperties", {}).get("name", "").upper(): item["objectId"]
             for item in presentation["layouts"]}
    examples = [s["slideProperties"]["layoutObjectId"] for s in presentation.get("slides", [])]
    blank = names.get("BLANK") or (examples[0] if examples else None)
    require(blank in layouts, "MASTER_LAYOUT_REQUIRED")
    roles = {"COVER": names.get("TITLE", blank), "SECTION": names.get("SECTION_HEADER", blank),
             "CONTENT": blank}
    return {"presentationId": master, "roles": roles, "layouts": layouts, "scale": width/720,
            "style": {"fonts": {"default": "Noto Sans JP"}, "roles": {"info": "#006DAE"}}}


def preflight(pages, template):
    list(slide_requests(pages, template, []))
    for page in pages:
        list(drawing(page, template))


def pt(n):
    return {"magnitude": n, "unit": "PT"}


def rgb(value):
    value = value.lstrip("#")
    return {"rgbColor": {key: int(value[i:i+2], 16)/255
                         for key, i in zip(("red", "green", "blue"), (0, 2, 4))}}


def element(pid, x, y, w, h):
    return {"pageObjectId": pid, "size": {"width": pt(w), "height": pt(h)},
            "transform": {"scaleX": 1, "scaleY": 1, "translateX": x, "translateY": y, "unit": "PT"}}


def update(oid, kind, props):
    field = kind.lower()+"Properties"
    return {"update"+kind+"Properties": {"objectId": oid, field: props, "fields": ",".join(props)}}


def box_requests(pid, oid, box, style):
    bounds = element(pid, box["x"], box["y"], box["w"], box["h"])
    yield {"createShape": {"objectId": oid, "shapeType": "RECTANGLE", "elementProperties": bounds}}
    invisible = {"propertyState": "NOT_RENDERED"}
    bg = {"solidFill": {"color": rgb(box["fill"])}} if box["fill"] else invisible
    yield update(oid, "Shape", {"shapeBackgroundFill": bg, "outline": invisible, "contentAlignment": "MIDDLE"})
    yield {"insertText": {"objectId": oid, "text": box["text"]}}
    font = {"fontFamily": style["fonts"]["default"], "fontSize": pt(box["size"]), "bold": box["bold"],
            "foregroundColor": {"opaqueColor": rgb(box["color"])}, "underline": False}
    if box["target"]:
        font["link"] = {"pageObjectId": "learn_"+box["target"]}
    elif box.get("related_url"):
        font["link"] = {"url": box["related_url"]}
    para = {"alignment": "CENTER" if box["center"] else "START", "lineSpacing": 100,
            "spaceAbove": pt(0), "spaceBelow": pt(0)}
    for name, props in (("Text", font), ("Paragraph", para)):
        yield {"update"+name+"Style": {"objectId": oid, "textRange": {"type": "ALL"},
                                         "style": props, "fields": ",".join(props)}}


def drawing(page, template):
    pid = "learn_"+page["key"]
    style = template["style"]
    scale = template.get("scale", 1)
    for i, box in enumerate(page["boxes"]):
        box = {**box, **{k: box[k]*scale for k in ("x", "y", "w", "h", "size")}}
        yield from box_requests(pid, f"{pid}_box{i}", box, style)
    for i, part in enumerate(page.get("artwork", [])):
        oid = f"{pid}_art{i}"
        kind = {"rect": "RECTANGLE", "ellipse": "ELLIPSE", "arrow": "RIGHT_ARROW",
                "triangle": "TRIANGLE", "diamond": "DIAMOND"}[part["shape"]]
        yield {"createShape": {"objectId": oid, "shapeType": kind, "elementProperties":
                               element(pid, *(part[k]*scale for k in ("x", "y", "w", "h")))}}
        off = {"propertyState": "NOT_RENDERED"}
        fill = {"solidFill": {"color": rgb(part["color"])}}
        outline = {"outlineFill": fill, "weight": pt(1.6*scale)}
        yield update(oid, "Shape", {"shapeBackgroundFill": off if part["outline"] else fill,
                                    "outline": outline if part["outline"] else off})
        yield {"updatePageElementAltText": {"objectId": oid, "description": part["description"]}}
    for i, (a, b) in enumerate(page["edges"]):
        oid = f"{pid}_wire{i}"
        yield {"createLine": {"objectId": oid, "lineCategory": "STRAIGHT",
                              "elementProperties": element(pid, 36, 80, 40, 1)}}
        yield update(oid, "Line", {
            "startConnection": {"connectedObjectId": f"{pid}_box{a}", "connectionSiteIndex": 3},
            "endConnection": {"connectedObjectId": f"{pid}_box{b}", "connectionSiteIndex": 1},
            "lineFill": {"solidFill": {"color": rgb(page.get("accent", style["roles"]["info"]))}},
            "weight": pt(2), "startArrow": "NONE", "endArrow": "FILL_ARROW",
        })


def layout(page, template):
    role = {"cover": "COVER", "section": "SECTION"}.get(page["kind"], "CONTENT")
    return template["layouts"][template["roles"][role]]["layoutId"]


def slide_requests(pages, template, original):
    # All destination slides must exist before adding pageObjectId links.
    for page in pages:
        yield {"createSlide": {"objectId": "learn_"+page["key"],
                               "slideLayoutReference": {"layoutId": layout(page, template)}}}
    for slide in original:
        yield {"deleteObject": {"objectId": slide["objectId"]}}


def text_runs(shape):
    return [item["textRun"] for item in shape["shape"]["text"]["textElements"] if "textRun" in item]


def readback(pages, slides, template):
    for page, slide in zip(pages, slides, strict=True):
        pid = "learn_"+page["key"]
        props = slide["slideProperties"]
        if slide["objectId"] != pid or props["layoutObjectId"] != layout(page, template):
            raise ValueError("wrong page or master")
        notes = props["notesPage"]
        speaker = notes["notesProperties"]["speakerNotesObjectId"]
        note = next(e for e in notes["pageElements"] if e["objectId"] == speaker)
        if "".join(run["content"] for run in text_runs(note)).rstrip("\n") != page["notes"]:
            raise ValueError("notes changed")
        objects = {e["objectId"]: e for e in slide["pageElements"]}
        if len(objects) != len(page["boxes"])+len(page["edges"])+len(page.get("artwork", [])):
            raise ValueError("unexpected placeholders")
        for i, part in enumerate(page.get("artwork", [])):
            if objects[f"{pid}_art{i}"].get("description") != part["description"]:
                raise ValueError("missing illustration description")
        for i, box in enumerate(page["boxes"]):
            runs = text_runs(objects[f"{pid}_box{i}"])
            if "".join(run["content"] for run in runs).rstrip("\n") != box["text"]:
                raise ValueError("text changed")
            if box["target"] and not any(run.get("style", {}).get("link", {}).get("pageObjectId")
                                         == "learn_"+box["target"] for run in runs):
                raise ValueError("broken link")
            if box.get("related_url") and not any(
                run.get("style", {}).get("link", {}).get("url") == box["related_url"] for run in runs
            ):
                raise ValueError("broken cross-deck link")
        for i, (a, b) in enumerate(page["edges"]):
            wire = objects[f"{pid}_wire{i}"]["line"]["lineProperties"]
            for end, idx, site in (("startConnection", a, 3), ("endConnection", b, 1)):
                if wire[end] != {"connectedObjectId": f"{pid}_box{idx}", "connectionSiteIndex": site}:
                    raise ValueError("detached connector")


def populate(api, copy_id, pages, template, slot=None, save=lambda: None):
    if copy_id == template["presentationId"]:
        raise ValueError("expected a new copy")
    if slot is None:
        slot = {}

    def snapshot(fields):
        return api.get(presentationId=copy_id, fields="revisionId,"+fields).execute()

    def send(requests, phase):
        for i in range(slot.get("offset", 0), len(requests), 400):
            body = {"requests": requests[i:i+400], "writeControl": {"requiredRevisionId": slot["revision"]}}
            result = api.batchUpdate(presentationId=copy_id, body=body).execute()
            slot.update(revision=result["writeControl"]["requiredRevisionId"], offset=i+400)
            save()
        slot.update(phase=phase, offset=0)
        save()

    original = snapshot("slides(objectId),layouts(objectId)")
    require(slot.get("revision", original["revisionId"]) == original["revisionId"], "GOOGLE_REVISION_CHANGED")
    if not {layout(p, template) for p in pages} <= {e["objectId"] for e in original["layouts"]}:
        raise ValueError("missing master layouts")
    if "revision" not in slot:
        slot.update(revision=original["revisionId"], original=original.get("slides", []), phase="create")
        save()
    if slot["phase"] == "create":
        send(list(slide_requests(pages, template, slot["original"])), "draw")
    blank = snapshot("slides(objectId,pageElements(objectId),slideProperties(notesPage(notesProperties)))")
    require(blank["revisionId"] == slot["revision"], "GOOGLE_REVISION_CHANGED")
    if "placeholders" not in slot:
        slot["placeholders"] = {s["objectId"]: [e["objectId"] for e in s.get("pageElements", [])]
                                for s in blank["slides"]}
        save()
    requests = []
    for page, slide in zip(pages, blank["slides"], strict=True):
        if "learn_"+page["key"] != slide["objectId"]:
            raise ValueError("wrong page order")
        # Only remove the newly created slides' placeholders, never master artwork.
        requests.extend({"deleteObject": {"objectId": oid}} for oid in slot["placeholders"][slide["objectId"]])
        requests.extend(drawing(page, template))
        speaker = slide["slideProperties"]["notesPage"]["notesProperties"]["speakerNotesObjectId"]
        requests.append({"insertText": {"objectId": speaker, "text": page["notes"]}})
    if slot["phase"] == "draw":
        send(requests, "readback")
    actual = snapshot("slides(objectId,pageElements,slideProperties(layoutObjectId,notesPage))")
    require(actual["revisionId"] == slot["revision"], "GOOGLE_REVISION_CHANGED")
    readback(pages, actual["slides"], template)


class Receipt:
    """Checkpoint the identity of each new object before editing it."""

    def __init__(self, path, request):
        self.path = path
        self.token = digest(request)
        if path.exists():
            self.state = decode(read_input_file(path))
            require(self.state["request"] == self.token, "DELIVERY_REQUEST_CHANGED")
        else:
            self.state = {"request": self.token, "run": uuid4().hex, "objects": {}}
            with path.open("xb") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(encoded(self.state))

    def save(self):
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as out:
            out.write(encoded(self.state))
        os.replace(out.name, self.path)

    def object(self, files, parent, key, name, mime, master=None, data=None):
        """Recover a committed create even if its response was lost."""
        slot = self.state["objects"].setdefault(key, {})
        mark = digest([self.state["run"], key]).split(":")[-1]
        props = {"nexusmithCourse": mark}
        if "id" not in slot:
            query = (f"'{parent}' in parents and trashed=false and "
                     f"appProperties has {{ key='nexusmithCourse' and value='{mark}' }}")
            existing = files.list(q=query, fields="nextPageToken,files(id)", supportsAllDrives=True,
                                  includeItemsFromAllDrives=True).execute()
            require(len(existing["files"]) <= 1 and not existing.get("nextPageToken"),
                    "DUPLICATE_DELIVERY_OBJECT")
            if existing["files"]:
                result = existing["files"][0]
            else:
                body = {"parents": [parent], "name": name, "appProperties": props}
                options = {"body": body, "fields": "id", "supportsAllDrives": True}
                if master:
                    result = files.copy(fileId=master, **options).execute()
                else:
                    body["mimeType"] = mime
                    if data is not None:
                        from googleapiclient.http import MediaInMemoryUpload
                        options["media_body"] = MediaInMemoryUpload(data, mimetype=mime)
                    result = files.create(**options).execute()
            slot["id"] = result["id"]
            self.save()
        obj = files.get(fileId=slot["id"], supportsAllDrives=True,
                        fields="id,parents,name,trashed,appProperties,mimeType,md5Checksum").execute()
        require(obj["id"] == slot["id"] and obj["parents"] == [parent] and not obj.get("trashed")
                and obj["name"] == name and obj["mimeType"] == mime
                and obj.get("appProperties", {}).get("nexusmithCourse") == mark
                and obj["id"] != master, "DELIVERY_TARGET_CHANGED")
        if data is not None:
            require(obj["md5Checksum"] == hashlib.md5(data, usedforsecurity=False).hexdigest(),
                    "DELIVERY_BYTES_CHANGED")
        return slot


def master_version(files, master):
    """Drive supplies a version even when the template owner only grants copy access."""
    with translate_failures("GOOGLE_MASTER_UNAVAILABLE"):
        metadata = files.get(fileId=master, supportsAllDrives=True,
                             fields="mimeType,trashed,version,capabilities(canCopy)").execute()
        require(metadata.get("mimeType") == SLIDES and not metadata.get("trashed")
                and metadata.get("version"), "GOOGLE_MASTER_UNAVAILABLE")
        require(metadata.get("capabilities", {}).get("canCopy"), "GOOGLE_MASTER_COPY_DENIED")
        return metadata["version"]


def publish(payload, template, slides, drive, receipt):
    files = drive.files()
    api = slides.presentations() if payload["decks"] else None
    folder = receipt.object(files, payload["parent"], "folder", "course", FOLDER)["id"]
    result = {"folder": "https://drive.google.com/drive/folders/"+folder, "presentations": [], "files": []}
    master = template["presentationId"] if template else None
    targets = {topic: receipt.object(files, folder, "slides/"+topic, topic, SLIDES, master=master)
               for topic in payload["decks"]}
    if master:
        require(master_version(files, master) == receipt.state["master_version"], "GOOGLE_MASTER_CHANGED")
    for topic, pages in payload["decks"].items():
        slot = targets[topic]
        did = slot["id"]
        if pages[-1].get("next_topic"):
            other = targets[pages[-1]["next_topic"]]["id"]
            pages[-1]["boxes"][-1]["related_url"] = (
                "https://docs.google.com/presentation/d/"+other+"/edit#slide=id.learn_cover")
        if template is None:
            design = load_template(None, api.get(presentationId=did, fields=TEMPLATE_FIELDS).execute())
        else:
            design = template
        if slot.get("done"):
            current = api.get(presentationId=did, fields="revisionId,slides(objectId,pageElements,"
                              "slideProperties(layoutObjectId,notesPage))").execute()
            require(current["revisionId"] == slot["revision"], "GOOGLE_REVISION_CHANGED")
            readback(pages, current["slides"], design)
        else:
            populate(api, did, pages, design, slot, receipt.save)
            slot["done"] = True
            receipt.save()
        result["presentations"].append("https://docs.google.com/presentation/d/"+did+"/edit")
    for name, data in payload.get("uploads", {}).items():
        ext = name.rsplit(".", 1)[1]
        mime = {"pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                "pdf": "application/pdf", "zip": "application/zip"}[ext]
        target = folder
        if "/" in name:
            sub, filename = name.split("/")
            target = receipt.object(files, folder, "folder/"+sub, sub, FOLDER)["id"]
        else:
            filename = name
        slot = receipt.object(files, target, "file/"+name, filename, mime, data=data)
        result["files"].append("https://drive.google.com/file/d/"+slot["id"]+"/view")
    return result


def prior_edition(path, parent, slides, drive):
    """Validate a managed edition before producing a separate, recoverable revision."""
    old = decode(read_input_file(path))
    folder = old["objects"]["folder"]["id"]
    metadata = drive.files().get(fileId=folder, fields="parents,trashed", supportsAllDrives=True).execute()
    require(metadata["parents"] == [parent] and not metadata.get("trashed"), "DELIVERY_TARGET_CHANGED")
    result = {}
    for key, item in old["objects"].items():
        if not key.startswith("slides/"):
            continue
        require(item.get("done") and item.get("revision"), "INCOMPLETE_PREVIOUS_EDITION")
        doc = drive.files().get(fileId=item["id"], supportsAllDrives=True,
                                fields="parents,trashed,appProperties").execute()
        mark = digest([old["run"], key]).split(":")[-1]
        require(doc["parents"] == [folder] and not doc.get("trashed") and
                doc.get("appProperties", {}).get("nexusmithCourse") == mark, "DELIVERY_TARGET_CHANGED")
        current = slides.presentations().get(presentationId=item["id"], fields="revisionId").execute()
        require(current["revisionId"] == item["revision"], "GOOGLE_REVISION_CHANGED")
        result[key] = {"id": item["id"], "revision": current["revisionId"]}
    require(result, "INCOMPLETE_PREVIOUS_EDITION")
    return {"folder": folder, "slides": result}


def deliver(args, decks, summary):
    from .learning_workflow import verified_delivery

    require(re.fullmatch(r"[A-Za-z0-9_-]+", args.google), "INVALID_DRIVE_PARENT")
    if args.google_master is not None:
        require(re.fullmatch(r"[A-Za-z0-9_-]+", args.google_master), "GOOGLE_MASTER_REQUIRED")
    require(not args.revise_from or args.google_master, "GOOGLE_MASTER_REQUIRED")
    require(args.receipt and not args.receipt.is_symlink(), "GOOGLE_RECEIPT_REQUIRED")
    with translate_failures("COURSE_VERIFICATION_FAILED"):
        uploads = verified_delivery(args.upload_from, summary, decks=decks,
                                    destination=args.google, master=args.google_master)
    native = {k: [asdict(p) for p in group] for k, group in decks.items()} if args.google_master else {}
    require(uploads or native, "EMPTY_DELIVERY")
    payload = {"parent": args.google, "decks": native, "uploads": uploads}
    request = {"master": args.google_master, "parent": args.google,
               "version": digest(payload["decks"]), "files": {k: digest(v) for k, v in uploads.items()}}
    slides, drive = services()
    if args.revise_from:
        require(args.revise_from.resolve() != args.receipt.resolve(), "NEW_RECEIPT_REQUIRED")
        with translate_failures("PREVIOUS_EDITION_UNAVAILABLE"):
            request["previous"] = prior_edition(args.revise_from, args.google, slides, drive)
    receipt = Receipt(args.receipt, request)
    if args.revise_from:
        receipt.state["recovery"] = request["previous"]
        receipt.save()
    try:
        with translate_failures("DRIVE_PARENT_UNAVAILABLE"):
            parent = drive.files().get(fileId=args.google, fields="mimeType,trashed,capabilities(canAddChildren)",
                                       supportsAllDrives=True).execute()
        require(parent["mimeType"] == FOLDER and not parent.get("trashed")
                and parent["capabilities"]["canAddChildren"], "DRIVE_PARENT_UNAVAILABLE")
        template = None
        if args.google_master and args.google_master != "bundled":
            version = master_version(drive.files(), args.google_master)
            require(receipt.state.get("master_version", version) == version, "GOOGLE_MASTER_CHANGED")
            with translate_failures("GOOGLE_MASTER_UNAVAILABLE"):
                original = slides.presentations().get(presentationId=args.google_master,
                                                      fields="revisionId,"+TEMPLATE_FIELDS).execute()
            if "master_revision" in receipt.state:
                require(receipt.state["master_revision"] == original.get("revisionId"), "GOOGLE_MASTER_CHANGED")
            require(master_version(drive.files(), args.google_master) == version, "GOOGLE_MASTER_CHANGED")
            receipt.state["master_version"] = version
            receipt.state.pop("master_revision", None)
            receipt.save()
            template = load_template(args.google_master, original)
            for pages in payload["decks"].values():
                preflight(pages, template)
        return publish(payload, template, slides, drive, receipt)
    except Problem:
        raise
    except Exception as exc:
        ids = [item["id"] for item in receipt.state["objects"].values() if "id" in item]
        raise Problem("GOOGLE_DELIVERY_INCOMPLETE" if ids else "GOOGLE_PREFLIGHT_FAILED",
                      status="failed", refs=ids) from exc
