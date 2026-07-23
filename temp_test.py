import requests, json
payloads = [
    {'start_location':'New York, NY, USA','finish_location':'Los Angeles, CA, USA'},
    {'start_location':'Chicago, IL, USA','finish_location':'Houston, TX, USA'},
    {'start_location':'Seattle, WA, USA','finish_location':'Miami, FL, USA'},
]
for payload in payloads:
    resp = requests.post('http://127.0.0.1:8000/api/plan-route/', json=payload, timeout=240)
    print('INPUT', payload)
    print('STATUS', resp.status_code)
    print(json.dumps(resp.json(), indent=2))
    print('---')
