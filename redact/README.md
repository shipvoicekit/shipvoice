# Transcript redactor (Blood)

The redactor behind `shipvoice.redact`. It reads a transcript as JSON on standard input and writes it back with personal
numbers, emails and names masked. The package grants only `.Stdio` and `.Env`, so Blood refuses to compile any file or
network access into it. Its WebAssembly build ships in the wheel as `src/shipvoice/redact/redact.wasm`.

With [Blood](https://github.com/anomalyco/blood) 0.0.26 and Clang 16 or later:

```sh
blood test && blood check && blood lint
blood build --target wasm32-wasi -o ../src/shipvoice/redact/redact.wasm   # CI checks the shipped one matches
blood build -o redact                                                     # a native binary, if you want one
echo '{"turns":[{"speaker":"caller","text":"my SIN is 046 454 286"}],"names":["John Doe"],"keep":["phones"]}' | ./redact
```

`keep` takes any of `phones`, `emails`, `postal`, `addresses` and `unknown_numbers`, the same as the `--keep-` flags.
`"tags": true` writes `<redaction type="credit_card"/>` instead of `[CARD]`.

| File | What it holds |
| --- | --- |
| `spoken.blood` | Splits text into words and turns spoken numbers into digits |
| `detect.blood` | Clue words, checksums, the patterns, and what each number is |
| `asked.blood` | Values that count only when asked for: security code, card expiry, date of birth, driver's licence |
| `dates.blood` | Dates as people say and write them |
| `address.blood` | Street addresses, units and postal codes read out |
| `marks.blood` | The turn each word is in, and matching phrases |
| `names.blood` | Names you pass, ignoring case, accents and apostrophes |
| `turns.blood` | Short replies of the other speaker while the caller reads out a number |
| `main.blood` | The command line and JSON transcripts |
| `*_tests.blood` | Tests |

Run it once per transcript; it keeps nothing between runs. The report gives offsets in bytes of UTF-8; the Python side
turns them into character offsets.
