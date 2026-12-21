"""Read-only preview of player and group identities in a v1 installation."""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from player.model import Document


def preview(doc: Document):
    users = doc.users()
    if len(users) > 65535:
        raise ValueError("PLAYER_ID_LIMIT")
    ids = {key: n for n, key in enumerate(sorted(users), 1)}
    return report(doc, ids)


def report(doc: Document, ids: dict[str, int]):
    """Use the caller's identity map for this document's assigned blocks."""
    users = doc.users()
    if set(ids) != users.keys() or len(set(ids.values())) != len(ids):
        raise ValueError("IDENTITY_MAP")
    members = defaultdict(list)
    players, unused, variants, routes, review = [], [], [], [], []
    speech = defaultdict(set)
    playable = set()

    for show, data in sorted(doc.shows.items()):
        for scene, assignment in sorted(data.assignments.items()):
            if doc.active.get(scene) != show:
                variants.append(dict(scene=scene, show=show, **assignment.model_dump()))
        for key, block in sorted(data.blocks.items()):
            uid = f"{show}:{key}"
            if uid not in ids:
                unused.append(uid)
                continue
            number = ids[uid]
            for scene in users[uid]:
                members[scene].append(number)
            if block.tracks:
                playable.add(uid)
            players.append(
                dict(
                    id=number,
                    source=uid,
                    name=block.name,
                    role=block.kind,
                    mode="playlist" if block.kind == "music" else "single",
                    tracks=len(block.tracks),
                )
            )

    groups = [
        dict(id=scene, name=name, show=doc.active.get(scene), players=sorted(members[scene]))
        for scene, name in sorted(doc.scenes.items())
    ]
    # AUTO in v1 considers speech routes from all active shows on this output.
    for show, links in sorted(doc.routes.items()):
        for link in links:
            uid = f"{show}:{link.block}"
            if uid in playable and doc.shows[show].blocks[link.block].kind == "messages":
                speech[link.output].add(ids[uid])

    for show, links in sorted(doc.routes.items()):
        for link in links:
            uid = f"{show}:{link.block}"
            row = dict(source=uid, output=link.output)
            if uid not in playable:
                review.append(dict(**row, reason="inactive-route"))
                continue
            triggers = set()
            if link.effect != "OFF":
                if link.trigger == "AUTO":
                    triggers = speech[link.output]
                else:
                    for key in link.sources:
                        source = f"{show}:{key}"
                        if source in playable:
                            triggers.add(ids[source])
                        else:
                            review.append(dict(**row, reason="inactive-trigger", trigger=source))
                if not triggers:
                    review.append(dict(**row, reason="no-triggers"))
            routes.append(
                dict(
                    player=ids[uid],
                    triggers=sorted(triggers),
                    **link.model_dump(exclude={"block", "sources"}),
                )
            )

    for output, sources in sorted(speech.items()):
        if len(sources) > 1:
            review.append(dict(reason="shared-output", output=output, players=sorted(sources)))
    return dict(
        previewOnly=True,
        players=players,
        groups=groups,
        routes=routes,
        inactiveBlocks=unused,
        inactiveAssignments=variants,
        review=review,
    )


def main():
    parser = argparse.ArgumentParser(description="Предпросмотр перехода с v1 без записи")
    parser.add_argument("document", type=Path, help="JSON установки v1")
    args = parser.parse_args()
    try:
        data = json.loads(args.document.read_bytes())
        required = {"schemaVersion", "scenes", "active", "shows", "routes", "messages", "outputs"}
        if not isinstance(data, dict) or not required.issubset(data):
            raise ValueError("DOCUMENT")
        report = preview(Document.model_validate(data))
    except (OSError, ValueError):
        parser.error("Не удалось прочитать полный документ установки v1 или назначить ID")
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
