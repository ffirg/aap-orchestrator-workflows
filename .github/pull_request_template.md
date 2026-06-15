## Description

Briefly describe what this pull request does and why it's needed.

## Type of Change

Please delete options that are not relevant:

- [ ] Bug fix (non-breaking change which fixes an issue)
- [ ] New feature (non-breaking change which adds functionality)
- [ ] Breaking change (fix or feature that would cause existing functionality to not work as expected)
- [ ] Documentation update
- [ ] Code refactoring (no functional changes)
- [ ] Performance improvement
- [ ] Test coverage improvement

## Changes Made

- [ ] List the specific changes made
- [ ] Be as detailed as necessary
- [ ] Include any new dependencies or configuration changes

## Related Issues

Fixes #(issue number)
Closes #(issue number)
Related to #(issue number)

## OpenAPI Changes (if applicable)

<!-- If this PR modifies src/nexus/schemas/openapi.yaml, you must address both checks below -->

**Tip:** Run `make check-openapi-breaking` locally to check for breaking changes before pushing!

### Companion UI PR (AAP-77399)

**Option 1 - Companion UI PR:**
- Companion UI PR: automation-nexus/nexus-ui#(number)

**Option 2 - No UI PR needed (spec-only change):**
- no-ui-pr: (detailed justification — e.g., "description-only change, no type impact — verified via contract regen")

### Breaking Changes Acknowledgment (AAP-77358)

<!-- If CI detects breaking changes, you MUST acknowledge them to allow merge -->

**If this PR introduces breaking changes:**
- breaking-change-ack: (detailed justification — minimum 20 chars — explaining why necessary, migration path, and how UI is updated)

**Example:**
- breaking-change-ack: Removing deprecated `created_by_id` field in favor of `created_by` object. UI PR #456 updates all references. Migration guide added to API docs.

<!-- See docs/openapi-companion-pr.md and docs/openapi-breaking-changes.md for details -->

## Testing

- [ ] I have run `make test` and all tests pass
- [ ] I have run `make test-coverage` and coverage is adequate
- [ ] I have run `make lint` and code passes all checks
- [ ] I have run `make format` to ensure consistent formatting
- [ ] I have added tests for new functionality
- [ ] I have tested the changes locally

## Local Verification Instructions

Please provide step-by-step instructions for reviewers to test your changes locally:

### Prerequisites
- [ ] List any specific environment setup required
- [ ] Note any configuration changes needed
- [ ] Mention any new dependencies to install

### Steps to Test Locally
1. [ ] Clone/pull the branch: `git checkout <branch-name>`
2. [ ] Install dependencies: `<command>`
3. [ ] Run setup commands: `<commands>`
4. [ ] Test the specific functionality: `<detailed steps>`
5. [ ] Verify expected behavior: `<what should happen>`

### Test Cases to Verify
- [ ] Positive test case: `<describe scenario and expected outcome>`
- [ ] Negative test case: `<describe edge case and expected behavior>`
- [ ] Regression test: `<ensure existing functionality still works>`

### Sample Data/Commands (if applicable)
```
<Provide any sample data, API calls, or commands reviewers can use to test>
```

## Code Quality Checklist

- [ ] Code follows the project's coding conventions
- [ ] All new code has proper type hints and passes `make typecheck`
- [ ] Complex logic includes appropriate comments
- [ ] No sensitive information (keys, passwords, etc.) is included
- [ ] Code is maintainable and follows existing patterns

## Documentation

- [ ] I have updated relevant documentation
- [ ] I have updated docstrings for new/modified functions
- [ ] README.md is updated if needed
- [ ] API documentation is updated if applicable

## Breaking Changes

If this is a breaking change, please describe:

1. What functionality is affected
2. How users can migrate their code
3. Any deprecation warnings added

## Screenshots/Demo (if applicable)

Add screenshots or GIFs to demonstrate the changes if they affect the UI or user experience.

## Additional Notes

Add any other context, concerns, or notes for reviewers here.

---

**For Reviewers:**
- [ ] Code review completed
- [ ] Tests are adequate and passing
- [ ] Documentation is complete and accurate
- [ ] Performance implications considered
- [ ] Security implications reviewed
