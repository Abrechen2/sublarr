# Contributing to Sublarr

Thank you for helping out. Sublarr is maintained by one person, so a short, focused report or change
gets a faster answer than a large one.

## Where to start

| You want to | Go to |
|---|---|
| Report a bug | [Bug report](https://github.com/Abrechen2/sublarr/issues/new?template=bug.yml) |
| Request a feature | [Feature request](https://github.com/Abrechen2/sublarr/issues/new?template=feature.yml). No Discussion is needed first. |
| Ask a question or get setup help | [Discord](https://discord.gg/WjatsKzHXz) or [Discussions](https://github.com/Abrechen2/sublarr/discussions) |
| Talk through an idea that is not a concrete request yet | [Discussions](https://github.com/Abrechen2/sublarr/discussions) |
| Report a security problem | Privately, as described in [SECURITY.md](SECURITY.md) |

Please search the existing issues first.

## Changing code

For anything bigger than a small fix, open an issue before you write it, so the approach can be
agreed and you do not build something that cannot be merged.

1. Fork the repository and branch from `master` (`feat/…`, `fix/…`, `docs/…`).
2. Set up the development environment:
   [sublarr.de/docs/development/contributing](https://sublarr.de/docs/development/contributing/).
3. Add a test that fails without your change.
4. Run the checks CI runs:

   ```bash
   # Backend
   cd backend
   ruff check . && ruff format --check .
   for lint in tools/lint_*.py; do python "$lint"; done
   python -m pytest

   # Frontend
   cd frontend
   npm run lint && npx tsc -b && npm run test -- --run && npm run build
   ```

5. Add a line to `CHANGELOG.md` under `[Unreleased]` if users will notice the change.
6. Open a pull request against `master` that says what changes, why, and how you tested it. Add
   screenshots for UI changes.

## Generating API types

The models in `backend/schemas/api_components.py` listed in `REGISTERED_COMPONENTS`
feed the OpenAPI schemas and `frontend/src/types/api.generated.ts`. After changing a model,
activate the backend Python environment and run these commands from the repository root.

```bash
npm ci
npm run types:generate
npm run build
```

Commit the generated file with the model. The root build and CI run `npm run types:check`
to catch stale output. The frontend-only build uses the checked-in types without Python.
The generator needs no running server or database.

Migrate one response at a time. Compare the model with the actual JSON in a route test
before using it. Follow the `CleanupRule` alias in `frontend/src/types/system.ts` and
derive request types separately when the server supplies fields.

## Conventions

- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`,
  `fix:`, `docs:`, `refactor:`, `test:`, `chore:`, `perf:`, `ci:`) and explain why.
- Code, comments and documentation are written in English.
- New text in the web UI needs both German and English strings in `frontend/src/i18n/locales/`.
- One topic per pull request.

## License

Contributions are licensed under [GPL-3.0](LICENSE).
