import json
from dataclasses import dataclass

from .storage import CHANNELS, Fault, fingerprint, integer, record, sequence, string
from .station_register.service import amendments as stock, restored
from .wash_query.service import amendments as wording
from .cycle_constraints.service import amendments as membership
from .load_features.service import amendments as register


@dataclass(frozen=True)
class Work:
    name: str
    input: dict

    @property
    def marker(self):
        return fingerprint(self.input)

    @property
    def effective(self):
        return integer(self.input.get('effective'), 'effective')


class Operations:
    def __init__(self, settings):
        self.projector = {'catalog': lambda previous, updates: stock(previous, updates, settings),
                          'dictionary': wording, 'policy': membership,
                          'signals': lambda previous, updates: register(previous, updates, settings)}
        self.entries = {'stage': self.registrar, 'publish':self.sign, 'cancel':self.cancel, 'rollback':self.reverse}

    def seed(self, db, payload):
        latest = [db.edition(shelf) for shelf in CHANNELS]
        if all(latest):
            return {edition.channel: edition.stamp() for edition in latest}
        if any(latest):
            raise Fault('PARTIAL_SEED', '需要一次提交全部必需册', 409)
        initialized = {}
        opening = integer(payload.get('effective'), 'effective')
        for shelf in CHANNELS:
            projected = self.projector[shelf]({}, payload.get(shelf))
            if projected.rejected:
                raise Fault('INVALID_REGISTER', f'{shelf} 初始明细包含拒绝项')
            initialized[shelf] = db.append(shelf,0,opening,projected.data,'initial').stamp()
        return initialized

    def apply(self, db, verb, request):
        form = record(request)
        operation = self.entries.get(verb)
        if operation is None:
            raise Fault('UNKNOWN_ACTION', '工作票无法使用此动作', 404)
        return operation(db, Work(string(form.get('ticket'),'ticket',90),form))

    def registrar(self, db, work):
        shelf = string(work.input.get('channel'), 'channel')
        if shelf not in self.projector:
            raise Fault('UNKNOWN_CHANNEL', '所选登记类型不可发布')
        active_work = db.draft(work.name)
        if active_work is None:
            db.replay('rollback/'+work.name, work.marker)
            base = integer(work.input.get('base'),'base',1)
            ops = sequence(work.input.get('operations'),'operations')
            before = db.require_base(shelf,base).data
            projected = self.projector[shelf](before, ops)
            db.put_draft(work.name,shelf,base,work.marker,projected)
            active_work = db.draft(work.name)
        if active_work['requested'] != work.marker:
            raise Fault('TICKET_CONFLICT','工单已用于不同的修改内容',409)
        package = {'ticket':work.name,'channel':shelf,'state':active_work['state'],**json.loads(active_work['line_items'])}
        if shelf == 'catalog':
            package.update(index_delta=json.loads(active_work['candidate'])['index_delta'])
        return package

    def sign(self, db, work):
        if (draft := db.draft(work.name)) is None:
            raise Fault('UNKNOWN_DRAFT','不存在可签发的草稿',404)
        section = draft['channel']
        rows = json.loads(draft['line_items'])
        issued = draft['release_revision']
        if issued is not None:
            binding = db.edition(section,revision=issued)
            if binding.effective != work.effective:
                raise Fault('TICKET_CONFLICT','已经在另一个时刻签发',409)
        else:
            if draft['state'] != 'staged' or not rows['accepted']:
                raise Fault('DRAFT_NOT_PUBLISHABLE','所选工单无法宣布生效',409)
            snapshot = json.loads(draft['candidate'])
            binding = db.append(section,draft['base_revision'],work.effective,snapshot,work.name)
            db.transition(work.name,'released',binding.revision)
        return dict(rows,state='released',ticket=work.name,channel=section,edition=binding.stamp())

    @staticmethod
    def cancel(db, work):
        known = db.draft(work.name)
        if not known:
            raise Fault('UNKNOWN_DRAFT','未找到待撤单草稿',404)
        if known['state'] == 'released':
            raise Fault('ALREADY_PUBLISHED','生效后请签发补偿记录',409)
        db.transition(work.name,'cancelled')
        return dict(state='cancelled',ticket=work.name)

    @staticmethod
    def reverse(db, work):
        token = 'rollback/'+work.name
        existing = db.replay(token,work.marker)
        if existing:
            return existing
        if db.draft(work.name):
            raise Fault('TICKET_CONFLICT','回滚单应使用独立编号',409)
        latest = integer(work.input.get('base'),'base',2)
        back = integer(work.input.get('target'),'target',1)
        if back >= latest:
            raise Fault('BAD_ROLLBACK','只可指向旧生效世代')
        current = db.require_base('catalog',latest)
        origin = db.edition('catalog',revision=back)
        if origin is None:
            raise Fault('UNKNOWN_REVISION','源世代不能回读',404)
        resumed = restored(origin.data,current.data)
        level = db.append('catalog',latest,work.effective,resumed,token,parent=back)
        response = {'ticket':work.name,'channel':'catalog','state':'released','edition':level.stamp(),
                    'restored_from':back,'index_delta':resumed['index_delta']}
        db.operation(token,work.marker,response)
        return response
