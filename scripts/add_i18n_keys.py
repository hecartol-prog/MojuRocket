import json

translations = {
  'pt': {'website': 'Website', 'buyerApp': 'App comprador'},
  'es': {'website': 'Website', 'buyerApp': 'App comprador'},
  'fr': {'website': 'Website', 'buyerApp': 'App acheteur'},
  'it': {'website': 'Website', 'buyerApp': 'App acquirente'},
  'de': {'website': 'Website', 'buyerApp': 'Kaufer-App'},
  'ru': {'website': 'Website', 'buyerApp': 'App pokupatelya'},
}
for lang, values in translations.items():
  path = f'/home/z/my-project/muju-rocket-app/frontend/messages/{lang}.json'
  with open(path) as f:
    data = json.load(f)
  data['navigation']['website'] = values['website']
  data['navigation']['buyerApp'] = values['buyerApp']
  with open(path, 'w') as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
  print(f'{lang} done')
