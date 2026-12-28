# Task authoring checklist

Created by `bench new <task-id>`. Work through this, deleting lines as you go.

1. **Fill in `task.toml`.** The full commit hash is required; `bench validate`
   rejects a short one.
2. **Pin the dependencies.** Uncomment the lockfile lines in the `Dockerfile`,
   then generate the lock:
   ```sh
   bench build <task-id>
   docker run --rm workbench-task/<task-id>:1.0 pip freeze > tasks/<task-id>/requirements.lock
   bench build <task-id> --rebuild
   ```
3. **Write `prompt.md`.** Outcome, not method. Name anything the tests depend
   on.
4. **Write the reference solution** and save it as `solution.patch`.
5. **Write behaviour tests** in `grader/tests/`.
6. **Write the check submissions** in `checks/` (see `checks/README.md`).
7. **Run `bench check <task-id>`** until all five checks pass.
8. **Run 5 trials**, read every transcript, and write `notes.md` with the
   failure analysis.

`bench build` refuses to proceed if `solution.patch`, `grader/` or `checks/`
end up inside the agent's image.
