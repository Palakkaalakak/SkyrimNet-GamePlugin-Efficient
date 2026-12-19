"""Check the two saved MultiProxy image routes; this can use provider quota."""

import argparse
import json
import sys
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check(port, expected, opener=None):
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    success = True
    for job in ('vision', 'vision_quality'):
        request = Request(f'http://127.0.0.1:{port}/config/routing/test',
                          data=json.dumps({'job': job}).encode(),
                          headers={'Content-Type': 'application/json', 'X-MultiProxy': '1'})
        try:
            with opener.open(request, timeout=180) as response:
                data = json.load(response)
            if not isinstance(data, dict) or not isinstance(data.get('line'), str):
                raise ValueError('Unexpected reply from MultiProxy')
            line = data['line']
            # MultiProxy appends skipped/failed models after the successful answerer.
            answer = line.split(' Model skipped · ', 1)[0].split(" Model didn't answer · ", 1)[0]
            ok = data.get('ok') is True
            if ok and expected and expected.casefold() not in answer.casefold():
                ok = False
                line += f' (Expected answerer: {expected}.)'
            print(f'{job}: {"PASS" if ok else "FAIL"} — {line}')
        except (URLError, OSError, ValueError) as error:
            ok = False
            print(f'{job}: FAIL — {error}', file=sys.stderr)
        success &= ok
    return 0 if success else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--expect-model', help='Require this model name in the successful answer from both routes')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    return check(args.port, args.expect_model)


if __name__ == '__main__':
    sys.exit(main())
