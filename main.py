import os
from collections import Counter

import util
from iCal import iCal
from reptile import data


def build_calendar(userid, subjects, episodes):
    icl = iCal()
    seen_uids = set()
    for subject in subjects:
        records = episodes[subject.id]
        # Keep the original UID for ordinary, uniquely numbered main episodes.
        # Extras and ambiguous numbers use the actual Bangumi record ID,
        # independent of air date, order, or other extras being present.
        counts = Counter(record.ep for record in records if record.type == 0)
        for record in records:
            if len(record.airdate) != 10:
                continue
            if record.type == 0 and record.ep > 0 and counts[record.ep] == 1:
                uid = util.genUUID(subject.id, record.ep, userid)
            else:
                if type(record.id) is not int or record.id <= 0:
                    raise ValueError("Missing stable Bangumi episode ID")
                uid = util.genUUID(subject.id, f"episode-{record.id}", userid)
            if uid in seen_uids:
                raise ValueError(f"Duplicate episode UID: {uid}")
            seen_uids.add(uid)
            icl.setEvent(
                summary=util.genSummary(subject.name, subject.name_cn, record.ep),
                time=util.genDate(record.airdate),
                uuid=uid,
                descripion=util.genDec(subject.summary, record.name_cn),
            )
    return icl


if __name__ == "__main__":
    userid = os.environ["USERID"]
    client = data(userid)
    client.getsubjects()
    client.geteps()
    build_calendar(userid, client.subjects, client.epdict).write()
