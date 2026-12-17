"""Validate the public Vue demo API. --live makes two billable chat turns."""
import argparse
import secrets

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='http://127.0.0.1:10000')
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=args.url.rstrip('/'), timeout=130, trust_env=False) as client:
        def call(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            if not response.is_success:
                raise SystemExit(f'{method} {path}: HTTP {response.status_code}')
            return response.json()

        assert call('GET', '/health')['mode'] == 'free_demo'
        assert call('GET', '/knowledge/stats')['total_chunks'] > 0
        assert call('GET', '/skills')['count'] > 0
        assert call('POST', '/search', params={'query': '退款'})['results']
        assert client.post('/chat', json={'message': 'hello', 'client_request_id': 'check'}).status_code == 401
        print('PASS health, knowledge search, Skills and visitor authentication')
        if args.live:
            token = call('POST', '/demo/session')['token']
            headers = {'X-EchoMind-Session': token}
            marker = 'CHECK-' + secrets.token_hex(4)
            payload = {'message': f'我的演示编号是 {marker}。登录接口报401，应该怎么排查？请简短回答。',
                       'client_request_id': secrets.token_hex(12), 'user_id': 'check'}
            first = call('POST', '/chat', json=payload, headers=headers)
            assert first['response'] and first['sources']
            receipt = call('POST', '/chat', json=payload, headers=headers)
            assert receipt == first
            second = call('POST', '/chat', headers=headers, json={'message': '我的演示编号是什么？只返回编号。',
                'conv_id': first['conv_id'], 'client_request_id': secrets.token_hex(12)})
            assert marker in second['response'], 'The second turn did not recall the first turn.'
            assert call('GET', '/trace/tool/' + first['request_id'], headers=headers)['found']
            print('PASS real model chat, retrieval evidence, two-turn memory, retry receipt and trace')


if __name__ == '__main__':
    main()
