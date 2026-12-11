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


def rayleigh_transmittance(optical_depth, mu):
    r"""Get the total (direct plus diffuse) Rayleigh transmittance along one path.

    This is the two-stream expression used by 6S and crefl (Vermote et al.,
    1997; Vermote and Tanré, 1992):

    .. math::

        T(\tau, \mu) = \frac{(2/3 + \mu) + (2/3 - \mu) e^{-\tau / \mu}}{4/3 + \tau}

    Args:
        optical_depth: Rayleigh optical depth.
        mu: Cosine of the zenith angle of the path, or the inverse of its air mass.

    """
    return ((2 / 3 + mu) + (2 / 3 - mu) * np.exp(-optical_depth / mu)) / (4 / 3 + optical_depth)


#: Coefficients of the polynomial approximation of the exponential integral E1 used by crefl
_E1_COEFFICIENTS = (-0.57721566, 0.99999193, -0.24991055, 0.05519968, -0.00976004, 0.00107857)


def spherical_albedo(optical_depth):
    r"""Get the spherical albedo of the Rayleigh atmosphere.

    This is the expression of crefl (``csalbr``) and 6S:

    .. math::

        S(\tau) = \frac{3\tau - E_3(\tau) (4 + 2\tau) + 2 e^{-\tau}}{4 + 3\tau}

    with the exponential integral :math:`E_3` from a polynomial
    approximation of :math:`E_1`, valid for optical depths up to one.

    Args:
        optical_depth: Rayleigh optical depth.

    """
    tau = optical_depth
    # the logarithm is singular at zero, where tau**2 * E1 vanishes
    safe_tau = np.where(tau > 0, tau, 1)
    poly = _E1_COEFFICIENTS[-1]
    for coefficient in _E1_COEFFICIENTS[-2::-1]:
        poly = poly * tau + coefficient
    exp_integral_1 = poly - np.log(safe_tau)
    exp_integral_3 = (np.exp(-tau) * (1 - tau) + tau * tau * exp_integral_1) / 2
    res = (3 * tau - exp_integral_3 * (4 + 2 * tau) + 2 * np.exp(-tau)) / (4 + 3 * tau)
    return _like_input(res, optical_depth)


def _like_input(res, original):
    """Give the result the floating point type of the input, and make it a scalar if the input was one."""
    dtype = getattr(original, "dtype", None)
    if dtype is not None and np.issubdtype(dtype, np.floating):
        res = res.astype(dtype, copy=False)
    if np.ndim(original) == 0 and isinstance(res, np.ndarray):
        res = res[()]
    return res


def li_shibata_airmass(cos_zenith):
    r"""Get the air mass of Li and Shibata (2006), which stays finite at the horizon.

    .. math::

        m(\cos\theta) = \frac{24.35}{2 \cos\theta + \sqrt{498.5225 \cos^2\theta + 1}}

    The cosine is clipped to the range 0 to 1, so the air mass stays at its
    horizon value of 24.35 for zenith angles beyond 90 degrees.

    Args:
        cos_zenith: Cosine of the zenith angle.

    """
    cosz = np.clip(cos_zenith, 0, 1)
    return 24.35 / (2 * cosz + np.sqrt(498.5225 * cosz * cosz + 1))


def plane_parallel_airmass(cos_zenith):
    """Get the air mass of a plane-parallel atmosphere, 1 / cos(zenith angle).

    It is singular at the horizon: use :func:`li_shibata_airmass` there.

    """
    return 1 / cos_zenith


#: Scale height of the atmosphere in meters, as in crefl
SCALE_HEIGHT = 8000.


def pressure_ratio(surface_height, scale_height=SCALE_HEIGHT):
    """Get the surface pressure relative to sea level from the height of the surface.

    The ratio is exp(-height / scale height). The Rayleigh optical depth and
    path reflectance above an elevated surface scale with it.

    Args:
        surface_height: Height of the surface in meters. Invalid (NaN)
            heights and None give a ratio of one.
        scale_height: Scale height of the atmosphere in meters.

    """
    if surface_height is None:
        return 1.
    res = np.exp(-surface_height / scale_height)
    return _like_input(np.where(np.isnan(res), 1, res), res)
