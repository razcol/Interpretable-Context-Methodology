# Review rules: <repo name>

Conventions the reviewer checks in this repo's changes. Replace each `<...>` with the repo's rule, or delete the section. A file that still holds only `<...>` placeholders defines no rule. Each rule says what to look for in an added line and what the fix is.

## Theme tokens

- <where colours, spacing and font sizes come from (for example the theme file path), and that an added literal value with a matching token is a finding>

## Figma rounding

- <how Figma values are rounded (for example px to the nearest step or token), and which values may stay exact>

## Transient props

- <which styled-component props must take the `$` prefix so they never reach the DOM>

## Redundant CSS

- <declarations that repeat a default or an inherited value (for example a border or an aspect ratio the base style already sets), and that an added one is a finding>

## Other conventions

- <any other convention, one bullet each, with the file or pattern it applies to>
