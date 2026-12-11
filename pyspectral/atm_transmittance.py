"""Atmospheric transmittance terms for the correction of shortwave imager bands.

Small pure functions for what is needed, on top of the atmospheric path
reflectance of the Rayleigh look-up tables, to turn a top of atmosphere
reflectance into a surface-like reflectance: the Rayleigh optical depth, the
Rayleigh transmittance and spherical albedo, the absorption by ozone, the air
mass and the scaling with surface pressure. They are combined in
:meth:`pyspectral.rayleigh.Rayleigh.get_corrected_reflectance`.

All functions work on scalars, numpy arrays and dask arrays.

"""

import numpy as np

try:
    from scipy.integrate import trapezoid
except ImportError:  # pragma: no cover
    from numpy import trapezoid


def rayleigh_optical_depth(wavelength):
    """Get the Rayleigh optical depth of the atmosphere at sea level.

    This is the fit of Bodhaine et al. (1999, eq. 30) for a pressure of
    1013.25 hPa, 45 degrees latitude and 360 ppm CO2, which is within 0.2 % of
    their full calculation between 0.25 and 0.85 micrometers (within 1 % up to
    1 micrometer).

    Args:
        wavelength: Wavelength in micrometers.

    """
    wvl2 = wavelength * wavelength
    return 0.0021520 * ((1.0455996 - 341.29061 / wvl2 - 0.90230850 * wvl2) /
                        (1 + 0.0027059889 / wvl2 - 85.968563 * wvl2))


def band_average(values, wavelength, response, weight=None):
    """Average a spectral quantity over a band.

    Args:
        values: The quantity at the wavelengths of the spectral response.
        wavelength: Wavelengths of the relative spectral response.
        response: Relative spectral response of the band.
        weight: Optional spectral weight at the same wavelengths, usually
            the solar irradiance, so that the average is weighted by the
            energy that the band receives.

    Returns:
        The integral of values * response * weight over wavelength, divided
        by the integral of response * weight.

    """
    weights = response if weight is None else response * weight
    return trapezoid(values * weights, wavelength) / trapezoid(weights, wavelength)


def band_rayleigh_optical_depth(wavelength, response, solar_irradiance=None):
    """Get the Rayleigh optical depth at sea level of a band.

    The optical depth of :func:`rayleigh_optical_depth` is averaged over the
    relative spectral response, weighted with the solar irradiance if given.

    Args:
        wavelength: Wavelengths of the relative spectral response in micrometers.
        response: Relative spectral response of the band.
        solar_irradiance: Optional solar irradiance at the same wavelengths.

    """
    return band_average(rayleigh_optical_depth(wavelength), wavelength, response, solar_irradiance)
