import argparse
from contextlib import suppress
from dataclasses import dataclass
import json
from os import environ
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .desk import SearchDesk
from .server import serve
from .settings import default_sample, disturbance_sample, read
from .storage import Fault
from .cycle_constraints.contracts import Reader


@dataclass
class Invocation:
    options: argparse.Namespace

    def reader(self):
        args = self.options
        if args.reader:
            return Reader.decode(read(args.reader))
        sample = read(default_sample())['reader'] if args.use_sample_reader else None
        return Reader.decode(sample) if sample is not None else Reader()

    def run(self):
        o = self.options
        if o.name == 'demo':
            return self.samples(o.dirty)
        app = SearchDesk(o.db)
        match o.name:
            case 'seed':
                return app.seed(o.file)
            case 'receipt':
                return app.receipt(o.identifier, self.reader())
            case 'editions':
                return app.editions(o.channel)
            case 'serve':
                if o.seed:
                    app.seed()
                serve(app, o.host, o.port)
                return None
            case 'rank-laundries':
                return app.query(read(o.file), self.reader())
            case 'recheck':
                return app.recheck(o.identifier, read(o.file), self.reader())
            case _:
                return app.apply(o.name, read(o.file))

    @staticmethod
    def samples(revise):
        fixture = read(default_sample())
        update = read(disturbance_sample())
        actor = Reader.decode(fixture['reader'])
        with TemporaryDirectory() as isolated:
            path = Path(isolated, 'desk.db')
            reference = lambda: update['clock']
            workbench = SearchDesk(path, clock=reference)
            workbench.seed()
            first = workbench.query(fixture['query'], actor)
            if not revise:
                return first
            mutations = tuple(workbench.apply(item['action'], item['payload']) for item in update['steps'])
            reading = SearchDesk(path, clock=reference)
            previous = 'CURRENT'
            try:
                reading.receipt(first['id'], actor)
            except Fault as condition:
                previous = condition.reason
            return {'before': first, 'changes': mutations, 'after_reopen': reading.query(update['query'], actor),
                    'previous_receipt': previous}


def verify_options():
    command = argparse.ArgumentParser(description='社区洗衣站周转特征换版')
    command.add_argument('--db', type=Path, default=environ.get('SERVICE_DB', 'state/register.sqlite3'))
    verbs = command.add_subparsers(dest='name', required=True)
    for key in ('seed', 'stage', 'publish', 'cancel', 'rollback'):
        verbs.add_parser(key).add_argument('--file', required=key != 'seed')
    for name in ('rank-laundries', 'receipt', 'recheck'):
        reader_form = verbs.add_parser(name)
        readers = reader_form.add_mutually_exclusive_group()
        readers.add_argument('--reader')
        readers.add_argument('--use-sample-reader', action='store_true')
        if name == 'receipt':
            reader_form.add_argument('identifier')
        elif name == 'recheck':
            reader_form.add_argument('identifier')
            reader_form.add_argument('--file', required=True, help='续用复算的查询时刻与约束')
        else:
            reader_form.add_argument('--file', required=True, help='按可用机时和可信兜底编排的可到站队列')
    sample = verbs.add_parser('demo')
    sample.add_argument('--dirty', action='store_true', default=False)
    verbs.add_parser('editions').add_argument('--channel')
    network = verbs.add_parser('serve')
    network.add_argument('--port', type=int, default=8000)
    network.add_argument('--host', default='127.0.0.1')
    network.add_argument('--seed', action='store_true')
    return command.parse_args()


def main():
    try:
        with suppress(KeyboardInterrupt):
            result = Invocation(verify_options()).run()
            if result is not None:
                print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except Fault as problem:
        json.dump({'error': problem.reason, 'message': str(problem)}, sys.stderr, ensure_ascii=False)
        print(file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
