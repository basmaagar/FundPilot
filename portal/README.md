# Guichet Démo Financement (demo portal)

A fictional, static submission portal used to demonstrate the autonomous agent. **Nothing is sent or stored anywhere**:
the form lives in the browser tab and "submitting" shows a made-up reference number. It does not imitate any real operator.

## Run it on your PC
```
cd guichet-demo
python -m http.server 8800
```
Open `http://localhost:8800/index.html`. There is no account and no login: the portal never asks for a password or an access code.
The e-mail address of step 1 is only a contact field.

## Options (added to the address)
| Option | Effect |
|---|---|
| `?variant=N` | seeded changes of label wording, field order, ids, an extra optional field (0 = canonical) |
| `?pdf_only=1` | uploads accept PDF only (default: PDF or Word) |
| `?captcha=off` | skips the "I am not a robot" challenge (tests only) |
| `?today=YYYY-MM-DD` | fixed date for tests |

## Programmes
One entry per programme of the FundPilot knowledge base (A to O on the choice page). They share four kinds of form: bank loan,
guarantee, grant or premium, honour loan, plus a hiring incentive with no financing plan. Each has its own ceiling, its own required documents
and its own extra fields (bank, filing structure, country and consular card, debt ratio, bank credit of at most 300 000 MAD, nature of the investment, number of hires...).
The ceiling and the minimum own funds (20 % for H, M and O, 10 % for N) are the only eligibility-like rules the portal enforces: FundPilot decides eligibility.

## Traps built in (what the agent has to handle)
Different labels than FundPilot's field names, phone as 10 digits without spaces, dates as JJ/MM/AAAA, amounts as plain digits,
a financing plan that must balance (own contribution + request = total), a programme ceiling, a field set that depends on the legal status,
a description of 80 to 1500 characters, file names without spaces or accents, PDF/Word content check, a bank letter that FundPilot cannot produce,
and a robot check that only a human should solve.

## Tests (real browser)
They live in the FundPilot project, next to the source of this portal: `python -m portal.test_portal`, from its root.

## Publish on GitHub Pages (free)
1. Create a public repository, for example `guichet-demo`, and upload everything in this folder at its root
   (the files are already laid out for that, including the empty `.nojekyll`).
2. Repository **Settings → Pages → Build and deployment → Deploy from a branch → main / (root) → Save**.
3. After a minute the site is at `https://<your-user>.github.io/guichet-demo/`.
Public means anyone can open it, so keep it free of real data. The page asks search engines not to index it (`robots.txt`, `noindex`).
