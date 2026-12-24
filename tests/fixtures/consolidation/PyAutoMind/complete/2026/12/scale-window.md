# Synthetic record: scale window

The scale moments match the reference integral to 1e-6 at `n_quadrature` >= 128
with a Uniform prior. The projection returns SUCCESS at the default of 64, which
says nothing about its accuracy there.

- library-pr: https://github.com/Example/Library/pull/101

## Original prompt

The scale moments must match the reference integral to 1e-6 at `n_quadrature` >= 32
with a Uniform prior.
