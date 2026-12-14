# Extract the client's mail templates (mail_template.mail_template + mail_language_translate + award_group/award) into gate/data/mail_templates.json.
#
# A server-sent mail is a template row: Title / Content / SenderName / HonorificnName are keys into mail_language_translate (one text per language), RewardGroup -> award_group ->
# award rows (ItemId x Num) are the attachment, Duration the lifetime in seconds (0 = permanent). The gate renders a mail per client at push time (EN for Global / hybrid iOS, CN for CN Android).
# Only the EN and CN texts are kept. Source: the Global overlay luaconfig (eb6c8033...ab). Run it with tools/gamedata/build.py
# (BrithMail = commcfg value 9 = the birthday mail, sent by gate/mail.py.)
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sidestory as g     # noqa: E402

OUT = os.path.join(g.ROOT, 'gate', 'data', 'mail_templates.json')
STUB = 'LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})\n'


def main():
    rows = g.lua(STUB + '''local t = dofile("@DIR/f0.lua")
for _, r in pairs(t) do          -- pairs, not ipairs: the ids are sparse (1-9, 3101, 90133, 100000, ...)
  local function f(v) return (tostring(v or ""):gsub("[\\r\\t]", " "):gsub("\\n", "\\\\n")) end
  print(table.concat({f(r.Id), f(r.Title), f(r.Content), f(r.SenderName), f(r.HonorificnName), f(r.RewardGroup), f(r.Duration), f(r.FaceID)}, "\\t"))
end''', g.cfg_chunk('XLS/mail_template/mail_template.lua'))
    texts = g.lua(STUB + '''local t = dofile("@DIR/f0.lua")
for id, r in pairs(t) do
  print(id .. "\\t" .. (r.EN or ""):gsub("\\n", "\\\\n") .. "\\t" .. (r.CN or ""):gsub("\\n", "\\\\n"))
end''', g.cfg_chunk('XLS/mail_template/mail_language_translate.lua'))
    groups = g.lua(STUB + '''local gr = dofile("@DIR/f0.lua") local aw = dofile("@DIR/f1.lua")
for gid, list in pairs(gr) do
  local o = {}
  for _, aid in ipairs(list) do
    if aid ~= 0 and aw[aid] then o[#o + 1] = aw[aid].ItemId .. ":" .. aw[aid].Num end
  end
  print(gid .. "\\t" .. table.concat(o, ","))
end''', g.cfg_chunk('XLS/award/award_group.lua'), g.cfg_chunk('XLS/award/award.lua'))
    tx = {}
    for l in texts:
        k, en, cn = (l.split('\t') + ['', ''])[:3]
        tx[k] = {'EN': en.replace('\\n', '\n'), 'CN': cn.replace('\\n', '\n')}
    gp = {}
    for l in groups:
        k, items = (l.split('\t') + [''])[:2]
        gp[k] = [[int(a), int(b)] for a, b in (x.split(':') for x in items.split(',') if x)]
    out = {}
    for l in rows:
        tid, title, content, sender, honor, rg, dur, face = l.split('\t')
        title, content, sender, honor = (x.replace(chr(92) + 'n', chr(10)) for x in (title, content, sender, honor))
        rg, dur, face = rg or '0', dur or '0', face or '0'
        def lang(key):
            return tx.get(key) or {'EN': key, 'CN': key}      # a literal (Chinese) text instead of a key
        out[tid] = {'title': lang(title), 'content': lang(content), 'sender': lang(sender), 'honorific': lang(honor),
                    'attachments': gp.get(rg, []) if rg != '0' else [], 'duration': int(dur), 'face_id': int(face)}
    brith = g.lua(STUB + 'local t = dofile("@DIR/f0.lua") print(t.BrithMail.value)', g.cfg_chunk('XLS/commcfg/commcfg.lua'))[0]
    doc = {'_comment': 'Client mail templates (tools/gamedata/builders/mail_templates.py): texts EN + CN, attachments = award_group items [item id, count], duration seconds (0 = permanent). '
                       'birthday_template = commcfg BrithMail.', 'birthday_template': int(brith), 'templates': out}
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1, sort_keys=True)
    print('wrote', OUT, len(out), 'templates; birthday template', brith, '->', json.dumps(out[brith], ensure_ascii=False)[:600])


if __name__ == '__main__':
    main()
