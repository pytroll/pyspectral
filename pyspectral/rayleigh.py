"""Atmospheric correction of shortwave imager bands in the wavelength range 400 to 800 nm."""

import functools
import itertools
import logging
import numbers
import os
from pathlib import Path

import h5py
import numpy as np

try:
    import dask.array as da
except ImportError:
    da = None

from geotiepoints.multilinear import MultilinearInterpolator

from pyspectral import atm_transmittance
from pyspectral.config import get_config
from pyspectral.rsr_reader import RelativeSpectralResponse
from pyspectral.solar import SolarIrradianceSpectrum
from pyspectral.utils import (
    AEROSOL_TYPES,
    ATM_CORRECTION_LUT_VERSION,
    ATMOSPHERES,
    BANDNAMES,
    INSTRUMENTS,
    download_luts,
    get_atm_correction_lut_version,
    get_central_wave,
    get_rayleigh_lut_dir,
)

LOG = logging.getLogger(__name__)


def _map_blocks_or_direct_call(func, *args, **kwargs):
    """Call dask's map_blocks or call func directly if dask is not available."""
    if da is None:
        kwargs.pop("meta", None)
        kwargs.pop("dtype", None)
        kwargs.pop("chunks", None)
        return func(*args, **kwargs)
    return da.map_blocks(func, *args, **kwargs)


def _clip_angles_inside_coordinate_range(zenith_angle, zenith_secant_max):
    """Clipping solar- or satellite zenith angles to be inside the allowed coordinate range.

    The "allowed" coordinate range is 0 to the angle corresponiding to a
    maximum secant. The maximum secant is here the maximum available in the
    Rayleigh LUT file.

    Also the nan's in the angle array are filled with zeros (0)!

    """
    clip_angle = np.nan_to_num(np.rad2deg(np.arccos(1. / zenith_secant_max)))
    zang = np.nan_to_num(zenith_angle)
    return np.clip(zang, 0, clip_angle)


def _multilinear_interpolation(axes, values, points):
    """Interpolate linearly in each dimension of a grid whose axes can have uneven steps.

    Args:
        axes: One strictly increasing 1D coordinate array (at least two nodes)
            for each dimension of ``values``.
        values: The values at the grid nodes.
        points: One array for each dimension, with the coordinates of the
            points to interpolate to. All of the same shape. Coordinates
            outside of an axis are clipped to the range of that axis.

    Returns:
        The interpolated values, with the shape of the points and the dtype of ``values``.

    """
    shape = points[0].shape
    lower_indices = []
    upper_weights = []
    for axis, point in zip(axes, points):
        point = np.clip(point.ravel(), axis[0], axis[-1])
        lower_index = np.clip(np.searchsorted(axis, point, side="right") - 1, 0, len(axis) - 2)
        lower = axis[lower_index]
        lower_indices.append(lower_index)
        upper_weights.append(((point - lower) / (axis[lower_index + 1] - lower)).astype(values.dtype, copy=False))

    res = np.zeros(lower_indices[0].shape, dtype=values.dtype)
    for corner in itertools.product((0, 1), repeat=len(axes)):
        weight = 1
        for is_upper, upper_weight in zip(corner, upper_weights):
            weight = weight * (upper_weight if is_upper else 1 - upper_weight)
        res += weight * values[tuple(index + is_upper for index, is_upper in zip(lower_indices, corner))]
    return res.reshape(shape)


#: Configuration option giving local LUT files to use instead of the downloaded ones:
#: ``{aerosol type: {atmosphere: path}}``
LUT_FILES_CONFIG_OPTION = "rayleigh_lut_files"

#: Sun zenith angle in degrees above which :meth:`Rayleigh.get_reflectance` freezes the path of an angle-axis LUT
DEFAULT_MAX_SUN_ZENITH = 88.0

#: Ozone column in atm-cm (1000 Dobson units) assumed for the atmosphere of a LUT that has no ``ozone_column``
#: attribute. The spectral shape of the path of the expanded rayleigh_only LUT fits 375 to 385 Dobson units.
DEFAULT_LUT_OZONE_COLUMN = 0.380

#: Air masses that :meth:`Rayleigh.get_corrected_reflectance` can compute, as functions of cos(zenith angle)
AIRMASS_FUNCTIONS = {
    "li_shibata": atm_transmittance.li_shibata_airmass,
    "plane": atm_transmittance.plane_parallel_airmass,
}


class RayleighConfigBaseClass(object):
    """A base class for the Atmospheric correction, handling the configuration and LUT download."""

    def __init__(self, aerosol_type, atm_type='us-standard'):
        """Initialize class and determine LUT to use."""
        options = get_config()
        self.do_download = 'download_from_internet' in options and options['download_from_internet']
        self._lutfiles_version_uptodate = False

        if atm_type not in ATMOSPHERES:
            raise AttributeError('Atmosphere type not supported! ' +
                                 'Need to be one of {}'.format(str(ATMOSPHERES)))

        self._aerosol_type = aerosol_type
        if aerosol_type not in AEROSOL_TYPES:
            raise AttributeError('Aerosol type not supported! ' +
                                 'Need to be one of {0}'.format(str(AEROSOL_TYPES)))

        if atm_type not in ATMOSPHERES.keys():
            LOG.error("Atmosphere type %s not supported", atm_type)

        LOG.info("Atmosphere chosen: %s", atm_type)

        if (self._aerosol_type in ATM_CORRECTION_LUT_VERSION and
                self._get_lutfiles_version() == get_atm_correction_lut_version(self._aerosol_type)['version']):
            self.lutfiles_version_uptodate = True

    def _get_lutfiles_version(self):
        """Get LUT file version.

        Check the version of the atm correction luts from the version file in the
        specific aerosol correction directory.

        """
        basedir = get_rayleigh_lut_dir(self._aerosol_type)
        lutfiles_version_path = os.path.join(basedir,
                                             get_atm_correction_lut_version(self._aerosol_type)['filename'])

        if not os.path.exists(lutfiles_version_path):
            return "v0.0.0"

        with open(lutfiles_version_path, 'r') as fpt:
            # Get the version from the file
            return fpt.readline().strip()

    @property
    def lutfiles_version_uptodate(self):
        """Tell whether LUT file is up to date or not."""
        return self._lutfiles_version_uptodate

    @lutfiles_version_uptodate.setter
    def lutfiles_version_uptodate(self, value):
        """Store whether LUT file is up to date or not."""
        self._lutfiles_version_uptodate = value


class Rayleigh(RayleighConfigBaseClass):
    """
    Container for the atmospheric correction of satellite imager bands.

    This class removes background contributions of Rayleigh scattering of
    molecules and Mie scattering and absorption by aerosols.

    """

    def __init__(self, platform_name, sensor, **kwargs):
        """Initialize class and determine LUT to use.

        Args:
            platform_name: Name of the satellite.
            sensor: Name of the instrument.
            atmosphere: Standard atmosphere of the LUT. Defaults to "us-standard".
            aerosol_type: Aerosol type of the LUT. Defaults to "marine_clean_aerosol".
            lut_filename: LUT file to use instead of the downloaded one for
                the atmosphere and aerosol type. It can be in the original
                format or in the angle format, see
                :func:`convert_lut_to_angle_format`. The
                ``rayleigh_lut_files`` configuration option does the same.
            max_sun_zenith: Sun zenith angle in degrees above which
                :meth:`get_reflectance` keeps the normalised path constant
                when the LUT is in the angle format. Defaults to 88, must be
                below 90. LUTs in the original format are limited by their
                largest sun zenith secant instead.

        """
        atm_type = kwargs.get('atmosphere', 'us-standard')
        aerosol_type = kwargs.get('aerosol_type', 'marine_clean_aerosol')

        self.max_sun_zenith = kwargs.get('max_sun_zenith', DEFAULT_MAX_SUN_ZENITH)
        if not 0 < self.max_sun_zenith < 90:
            raise ValueError(f"max_sun_zenith must be between 0 and 90 degrees, got {self.max_sun_zenith}")

        super(Rayleigh, self).__init__(aerosol_type, atm_type)
        self._band_properties = {}
        self._lut_ozone_column = None
        self.sensor = normalize_sensor(platform_name, sensor)
        self.platform_name = platform_name

        rayleigh_path = get_rayleigh_lut_dir(aerosol_type)
        ext = atm_type.replace(' ', '_')
        lutname = "rayleigh_lut_{0}.h5".format(ext)
        local_lut_filename = kwargs.get('lut_filename') or _get_configured_lut_filename(aerosol_type, atm_type)
        self.reflectance_lut_filename = Path(local_lut_filename or rayleigh_path / lutname)
        LOG.debug(f"LUT filename: {self.reflectance_lut_filename}")

        if local_lut_filename is None and not self.lutfiles_version_uptodate and self.do_download:
            LOG.info("Rayleigh LUT files not up to date, will download from internet...")
            download_luts(aerosol_types=[aerosol_type])

    def _get_effective_wavelength_and_band_name(self, band_name_or_wavelength):
        """Get the effective wavelength in nanometers and name of the band/channel.

        The provided argument can be either the name of a band/channel that
        pyspectral knows about in its RSR files or it can be a wavelength
        specified in micrometers. If a wavelength is provided it is converted
        to nanometers and returned. If a band name is provided then it is used
        to lookup the spectral response and determine an effective wavelength
        useful for rayleigh correction.

        Returns:
            A two element tuple of (wavelength in nanometers, name of band). If
            a wavelength is provided then the band name is a string
            representation of the wavelength.

        """
        # Get wavelength in nm for band:
        if isinstance(band_name_or_wavelength, numbers.Real):
            LOG.warning('A wavelength is provided instead of band name - ' +
                        'disregard the relative spectral responses and assume ' +
                        'it is the effective wavelength: %f (micro meter)', band_name_or_wavelength)
            wvl = band_name_or_wavelength
            band_name = f'{wvl:f}um'
        else:
            band_name = band_name_or_wavelength
            wvl = _get_rsr_wavelength_from_band_name(
                self.platform_name,
                self.sensor,
                band_name,
            )
            band_name_map = BANDNAMES.get(self.sensor, BANDNAMES['generic'])
            band_name_or_wavelength = band_name_map.get(band_name, band_name)
        LOG.debug("Band name: %s  Effective wavelength: %fum", band_name_or_wavelength, wvl)
        return wvl * 1000.0, band_name

    @staticmethod
    def _interp_rayleigh_refl_by_angles(sun_zenith, sat_zenith, azidiff,
                                        rayleigh_refl, reflectance_lut_filename):
        azid_coord, satz_sec_coord, sunz_sec_coord = get_reflectance_lut_from_file(
            reflectance_lut_filename)
        azid_coord = azid_coord.astype(rayleigh_refl.dtype, copy=False)
        satz_sec_coord = satz_sec_coord.astype(rayleigh_refl.dtype, copy=False)
        sunz_sec_coord = sunz_sec_coord.astype(rayleigh_refl.dtype, copy=False)

        sun_zenith = _clip_angles_inside_coordinate_range(sun_zenith, sunz_sec_coord.max())
        sunzsec = 1. / np.cos(np.deg2rad(sun_zenith))

        sat_zenith = _clip_angles_inside_coordinate_range(sat_zenith, satz_sec_coord.max())
        satzsec = 1. / np.cos(np.deg2rad(sat_zenith))

        smin = [sunz_sec_coord[0], azid_coord[0], satz_sec_coord[0]]
        smax = [sunz_sec_coord[-1], azid_coord[-1], satz_sec_coord[-1]]
        orders = [len(sunz_sec_coord), len(azid_coord), len(satz_sec_coord)]
        f_3d_grid = np.atleast_2d(rayleigh_refl.ravel())

        minterp = MultilinearInterpolator(smin, smax, orders, dtype=rayleigh_refl.dtype)
        minterp.set_values(f_3d_grid)
        interp_points2 = np.vstack((sunzsec.ravel(), 180 - azidiff.ravel(), satzsec.ravel()))
        res = minterp(interp_points2)
        res *= 100
        return res.reshape(sunzsec.shape)

    @staticmethod
    def _interp_path_reflectance_by_angles(sun_zenith, sat_zenith, azidiff,
                                           path_refl, reflectance_lut_filename):
        """Interpolate the un-normalised path reflectance in percent, from a LUT in either format."""
        if not lut_has_angle_axes(reflectance_lut_filename):
            return Rayleigh._unnormalised_rayleigh_refl_by_angles(sun_zenith, sat_zenith, azidiff,
                                                                  path_refl, reflectance_lut_filename)
        azid_coord, satz_coord, sunz_coord = get_path_reflectance_lut_axes_from_file(reflectance_lut_filename)
        axes = tuple(coord.astype(path_refl.dtype, copy=False) for coord in (sunz_coord, azid_coord, satz_coord))
        res = _multilinear_interpolation(axes, path_refl,
                                         (np.nan_to_num(sun_zenith), 180 - azidiff, np.nan_to_num(sat_zenith)))
        res *= 100
        return res

    @staticmethod
    def _interp_normalised_refl_by_angles(sun_zenith, sat_zenith, azidiff,
                                          rayleigh_refl, reflectance_lut_filename, max_sun_zenith):
        """Interpolate the path reflectance over cos(sun zenith angle) in percent, from a LUT in either format."""
        if not lut_has_angle_axes(reflectance_lut_filename):
            return Rayleigh._interp_rayleigh_refl_by_angles(sun_zenith, sat_zenith, azidiff,
                                                            rayleigh_refl, reflectance_lut_filename)
        sun_zenith = np.clip(np.nan_to_num(sun_zenith), 0, max_sun_zenith)
        res = Rayleigh._interp_path_reflectance_by_angles(sun_zenith, sat_zenith, azidiff,
                                                          rayleigh_refl, reflectance_lut_filename)
        res /= np.cos(np.deg2rad(sun_zenith))
        return res

    @staticmethod
    def _unnormalised_rayleigh_refl_by_angles(sun_zenith, sat_zenith, azidiff,
                                              rayleigh_refl, reflectance_lut_filename):
        """Interpolate a LUT in the original format and take its 1 / cos(sun zenith angle) normalisation out."""
        res = Rayleigh._interp_rayleigh_refl_by_angles(sun_zenith, sat_zenith, azidiff,
                                                       rayleigh_refl, reflectance_lut_filename)
        sunz_sec_coord = get_reflectance_lut_from_file(reflectance_lut_filename)[2].astype(rayleigh_refl.dtype)
        sun_zenith = _clip_angles_inside_coordinate_range(sun_zenith, sunz_sec_coord.max())
        res *= np.cos(np.deg2rad(sun_zenith))
        return res

    def get_reflectance(self, sun_zenith, sat_zenith, azidiff,
                        band_name_or_wavelength, redband=None):
        """Get the reflectance from the three sun-sat angles.

        This is the atmospheric path reflectance in percent, normalised by
        the cosine of the sun zenith angle (the plane-parallel air mass), to
        subtract from observations normalised in the same way.

        That normalisation is singular at the terminator. With a LUT in the
        original format (zenith secant axes) the angles are clipped to the
        range of the LUT, so the result stays at its value for the largest
        sun zenith angle (87.7 degrees) and satellite zenith angle (70.5
        degrees) of the LUT. With a LUT in the angle format, the sun zenith
        angle is clipped to ``max_sun_zenith`` (88 degrees unless given to
        the constructor), and the satellite zenith angle to the range of the
        LUT. Use :meth:`get_path_reflectance` with an air mass that stays
        finite at the horizon to correct up to and beyond the terminator.

        """
        return self._get_reflectance(self._interp_normalised_refl_by_angles, sun_zenith, sat_zenith, azidiff,
                                     band_name_or_wavelength, redband, max_sun_zenith=self.max_sun_zenith)

    def get_path_reflectance(self, sun_zenith, sat_zenith, azidiff,
                             band_name_or_wavelength, redband=None, airmass=None):
        r"""Get the atmospheric path reflectance without air mass normalisation, in percent.

        This is the path reflectance relative to the solar irradiance on a
        surface perpendicular to the sun's rays, that is
        :math:`\pi L / E_0` and not :math:`\pi L / (E_0 \cos\theta_0)`
        as returned by :meth:`get_reflectance`. It stays finite and smooth
        through the terminator, so it is what to use at low sun: multiply it
        by the air mass with which the observations were normalised, which
        can be passed as ``airmass``, and subtract the result from them.

        Angles outside of the LUT's axes are clipped to the range of the axes,
        and invalid (NaN) angles are treated as zero, as in
        :meth:`get_reflectance`. Beyond the largest sun zenith angle of the
        LUT the path therefore stays at the value of the LUT's last row.

        Args:
            sun_zenith: Sun zenith angles in degrees. They may exceed 90 degrees.
            sat_zenith: Satellite zenith angles in degrees.
            azidiff: Sun-satellite azimuth difference angles in degrees.
            band_name_or_wavelength: Band name, or effective wavelength in micrometers.
            redband: Optional reflectances in percent of a red band, to
                reduce the path reflectance over bright scenes like
                :meth:`get_reflectance` does.
            airmass: Optional array of the shape of the angles to multiply
                the path reflectance with, for example the Li and Shibata
                (2006) air mass that the observations were normalised with.

        Returns:
            The path reflectance in percent, clipped to the range 0 to 100.

        """
        return self._get_reflectance(self._interp_path_reflectance_by_angles, sun_zenith, sat_zenith, azidiff,
                                     band_name_or_wavelength, redband, airmass)

    def _get_reflectance(self, interp_by_angles, sun_zenith, sat_zenith, azidiff,
                         band_name_or_wavelength, redband=None, airmass=None, **interp_kwargs):
        # if the user gave us non-dask arrays we'll use the dask
        # version of the algorithm but return numpy arrays back
        compute = da is not None and not isinstance(sun_zenith, da.Array)

        wvl, band_name = self._get_effective_wavelength_and_band_name(band_name_or_wavelength)
        repr_arr = sun_zenith if redband is None else redband
        try:
            rayleigh_refl = _get_wavelength_adjusted_lut_rayleigh_reflectance(
                self.reflectance_lut_filename, wvl)
        except ValueError:
            LOG.warning("Effective wavelength for band %s outside "
                        "nominal 400-800 nm range!", str(band_name))
            LOG.info("Setting the rayleigh/aerosol reflectance contribution to zero!")
            zeros_like = np.zeros_like if isinstance(repr_arr, np.ndarray) else da.zeros_like
            res = zeros_like(repr_arr)
        else:
            rayleigh_refl = rayleigh_refl.astype(repr_arr.dtype, copy=False)
            res = _map_blocks_or_direct_call(interp_by_angles,
                                             sun_zenith, sat_zenith, azidiff, rayleigh_refl,
                                             self.reflectance_lut_filename,
                                             **interp_kwargs,
                                             meta=np.array((), dtype=repr_arr.dtype),
                                             dtype=repr_arr.dtype,
                                             chunks=getattr(azidiff, "chunks", None))

        if redband is not None:
            res = _map_blocks_or_direct_call(self._relax_rayleigh_refl_correction_where_cloudy,
                                             redband, res,
                                             meta=np.array((), dtype=res.dtype),
                                             dtype=res.dtype,
                                             chunks=getattr(res, "chunks", None))

        if airmass is not None:
            res = (res * airmass).astype(res.dtype)
        res = np.clip(res, 0, 100)
        if compute and da is not None and isinstance(res, da.Array):
            res = res.compute()
        return res

    @property
    def lut_ozone_column(self):
        """Get the ozone column of the atmosphere that the LUT was computed for, in atm-cm.

        It is read from the ``ozone_column`` attribute of the LUT file, which
        is in Dobson units. :data:`DEFAULT_LUT_OZONE_COLUMN` is used for
        files without it.

        """
        if self._lut_ozone_column is None:
            with h5py.File(self.reflectance_lut_filename, "r") as h5f:
                ozone_column = h5f.attrs.get("ozone_column")
            self._lut_ozone_column = (DEFAULT_LUT_OZONE_COLUMN if ozone_column is None
                                      else float(np.squeeze(ozone_column)) / 1000)
        return self._lut_ozone_column

    def get_rayleigh_optical_depth(self, band_name_or_wavelength):
        """Get the Rayleigh optical depth of the atmosphere at sea level for a band.

        For a band name, the optical depth of Bodhaine et al. (1999) is
        averaged over the relative spectral response of the band, weighted
        with the solar irradiance. For a wavelength in micrometers, it is
        the optical depth at that wavelength.

        """
        return self._get_band_properties(band_name_or_wavelength)[0]

    def get_ozone_absorption_coefficient(self, band_name_or_wavelength):
        """Get the absorption coefficient of ozone in 1 / atm-cm for a band.

        For a band name, the coefficient is averaged over the relative
        spectral response of the band, weighted with the solar irradiance.
        For a wavelength in micrometers, it is the coefficient at that
        wavelength.

        """
        return self._get_band_properties(band_name_or_wavelength)[1]

    def _get_band_properties(self, band_name_or_wavelength):
        """Get the Rayleigh optical depth at sea level and the ozone absorption coefficient of a band."""
        if band_name_or_wavelength not in self._band_properties:
            if isinstance(band_name_or_wavelength, numbers.Real):
                properties = (atm_transmittance.rayleigh_optical_depth(band_name_or_wavelength),
                              atm_transmittance.ozone_absorption_coefficient(band_name_or_wavelength))
            else:
                wavelength, response = _get_rsr_from_band_name(self.platform_name, self.sensor,
                                                               band_name_or_wavelength)
                solar_wavelength, solar_irradiance = _get_solar_irradiance_spectrum()
                irradiance = np.interp(wavelength, solar_wavelength, solar_irradiance)
                properties = (
                    atm_transmittance.band_rayleigh_optical_depth(wavelength, response, irradiance),
                    atm_transmittance.band_ozone_absorption_coefficient(wavelength, response, irradiance))
            self._band_properties[band_name_or_wavelength] = tuple(float(value) for value in properties)
        return self._band_properties[band_name_or_wavelength]

    def get_corrected_reflectance(self, refl, sun_zenith, sat_zenith, azidiff, band_name_or_wavelength, *,
                                  sun_airmass=None, sat_airmass=None, airmass="li_shibata", surface_height=None,
                                  ozone=0.300, lut_ozone=None, transmittance=True, ozone_correction=True,
                                  elevation=True, spherical_albedo=True, redband=None, return_path=False):
        r"""Correct top of atmosphere reflectances for the Rayleigh atmosphere, to get surface-like reflectances.

        Where subtracting :meth:`get_reflectance` only takes the atmospheric
        path reflectance away, this also undoes what the atmosphere does to
        the light on its way down to the surface and up to the satellite.
        With :math:`m_s` and :math:`m_v` the sun and view air masses,
        :math:`\mu = 1 / m`, :math:`p = e^{-h / 8000 m}` the pressure at
        the surface relative to sea level, :math:`\tau = \tau_0 p` the
        Rayleigh optical depth and :math:`U` the ozone column:

        .. math::

            \rho_{path} &= \rho_{LUT} m_s p \, e^{k_{O_3} (U_{LUT} - U) (m_s + m_v)}

            x &= \frac{\rho_{TOA} - \rho_{path}}{e^{-k_{O_3} U (m_s + m_v)} \, T(\tau, \mu_s) \, T(\tau, \mu_v)}

            \rho &= \frac{x}{1 + x S(\tau)}

        with the transmittance :math:`T`, the spherical albedo :math:`S`
        and the other terms from :mod:`pyspectral.atm_transmittance`, and
        :math:`\rho_{LUT}` the path reflectance without air mass
        normalisation of :meth:`get_path_reflectance`. Every term can be
        switched off. With all of them off and no surface height the result
        is the reflectance minus the path reflectance, and with
        ``airmass="plane"`` it is identical to subtracting
        :meth:`get_reflectance` from the reflectance.

        Dask arrays stay lazy, the result has the dtype of the reflectances.
        Aerosols and absorption by other gases than ozone are not corrected.

        Args:
            refl: Top of atmosphere reflectances in percent, normalised with
                the sun air mass :math:`m_s`.
            sun_zenith: Sun zenith angles in degrees.
            sat_zenith: Satellite zenith angles in degrees.
            azidiff: Sun-satellite azimuth difference angles in degrees.
            band_name_or_wavelength: Band name, or effective wavelength in
                micrometers. For a band name, the Rayleigh optical depth and
                the ozone absorption coefficient are integrated over the
                spectral response of the band.
            sun_airmass: The air mass that the reflectances were normalised
                with. Give it whenever it is at hand, so that it is exactly
                the same one. If not given, it is computed as ``airmass`` says.
            sat_airmass: The air mass of the path to the satellite. If not
                given, it is computed as ``airmass`` says.
            airmass: The air mass to compute where none is given:
                "li_shibata" for the one of Li and Shibata (2006), which
                stays finite at the horizon, or "plane" for
                1 / cos(zenith angle). With "plane" the path reflectance is
                that of :meth:`get_reflectance`, including its limit at
                ``max_sun_zenith``.
            surface_height: Height of the surface in meters, an array or a
                number. Invalid (NaN) heights and None are taken as sea level.
            ozone: Ozone column in atm-cm (0.3 is 300 Dobson units), an
                array or a number.
            lut_ozone: Ozone column in atm-cm of the atmosphere that the LUT
                was computed for. Defaults to :attr:`lut_ozone_column`. The
                path reflectance of the LUT includes the absorption by that
                ozone, and is brought to the ozone column of the observations.
            transmittance: Divide by the Rayleigh transmittance on the way down and up.
            ozone_correction: Correct for the absorption by ozone.
            elevation: Scale the path reflectance and the optical depth with
                the pressure at the height of the surface.
            spherical_albedo: Correct for the spherical albedo of the atmosphere.
            redband: Optional reflectances in percent of a red band,
                normalised like ``refl``, to fade the correction out over
                bright scenes: it is applied in full up to 20 %, and not at
                all from 100 %, as :meth:`get_reflectance` does with its
                ``redband``.
            return_path: Also return the path reflectance that was subtracted.

        Returns:
            The corrected reflectances in percent. With ``return_path`` a
            tuple of these and the path reflectance :math:`\rho_{path}` in
            percent: normalised with the sun air mass, scaled to the height
            of the surface and with the ozone absorption of the
            observations, and before the fading over bright scenes.

        """
        if airmass not in AIRMASS_FUNCTIONS:
            raise ValueError(f"Unknown air mass '{airmass}', must be one of {sorted(AIRMASS_FUNCTIONS)}")
        absorption = self.get_ozone_absorption_coefficient(band_name_or_wavelength) if ozone_correction else 0.
        if absorption == 0:
            ozone = lut_ozone = 0.
        elif lut_ozone is None:
            lut_ozone = self.lut_ozone_column

        arrays = _as_one_array_type(refl=refl, sun_zenith=sun_zenith, sat_zenith=sat_zenith, azidiff=azidiff,
                                    sun_airmass=sun_airmass, sat_airmass=sat_airmass, redband=redband, ozone=ozone,
                                    surface_height=surface_height if elevation else None)
        refl = arrays["refl"]
        angles = (arrays["sun_zenith"], arrays["sat_zenith"], arrays["azidiff"])
        if sun_airmass is None and airmass == "plane":
            # the plane-parallel normalisation with its limits at low sun, exactly as get_reflectance does it
            path = self._get_reflectance(self._interp_normalised_refl_by_angles, *angles,
                                         band_name_or_wavelength, max_sun_zenith=self.max_sun_zenith)
            path_is_normalised = True
        else:
            path = self._get_reflectance(self._interp_path_reflectance_by_angles, *angles, band_name_or_wavelength)
            path_is_normalised = False

        geometry = (arrays["sun_zenith"], arrays["sat_zenith"], arrays["sun_airmass"], arrays["sat_airmass"],
                    arrays["surface_height"], arrays["ozone"])
        settings = {"airmass": airmass, "max_zenith": self.max_sun_zenith, "absorption": absorption}
        path = _call_on_blocks(self._normalise_and_scale_path, path, *geometry, lut_ozone=lut_ozone,
                               path_is_normalised=path_is_normalised, out_dtype=refl.dtype, **settings)
        optical_depth = self.get_rayleigh_optical_depth(band_name_or_wavelength)
        res = _call_on_blocks(self._correct_reflectance, refl, path, *geometry, arrays["redband"],
                              optical_depth=optical_depth, transmittance=transmittance,
                              spherical_albedo=spherical_albedo, **settings)
        return (res, path) if return_path else res

    @staticmethod
    def _normalise_and_scale_path(path, sun_zenith, sat_zenith, sun_airmass, sat_airmass, surface_height, ozone,
                                  airmass, max_zenith, absorption, lut_ozone, path_is_normalised, out_dtype):
        """Get the path as it is in the observations of one block of data.

        That is for their air mass normalisation, surface height and ozone column.

        """
        sun_airmass = _get_airmass(sun_zenith, sun_airmass, airmass, max_zenith)
        if not path_is_normalised:
            path = path * sun_airmass
        if surface_height is not None:
            path = path * atm_transmittance.pressure_ratio(surface_height)
        if absorption:
            two_way_airmass = sun_airmass + _get_airmass(sat_zenith, sat_airmass, airmass, max_zenith)
            # the path of the LUT has the absorption by the ozone of the LUT's atmosphere in it
            path = path / atm_transmittance.gas_transmittance(absorption, lut_ozone - ozone, two_way_airmass)
        return path.astype(out_dtype, copy=False)

    @staticmethod
    def _correct_reflectance(refl, path, sun_zenith, sat_zenith, sun_airmass, sat_airmass, surface_height, ozone,
                             redband, airmass, max_zenith, absorption, optical_depth, transmittance,
                             spherical_albedo):
        """Correct the reflectances of one block of data."""
        sun_airmass = _get_airmass(sun_zenith, sun_airmass, airmass, max_zenith)
        sat_airmass = _get_airmass(sat_zenith, sat_airmass, airmass, max_zenith)
        surface = refl - path
        if absorption:
            surface = surface / atm_transmittance.gas_transmittance(absorption, ozone, sun_airmass + sat_airmass)
        if transmittance or spherical_albedo:
            optical_depth = optical_depth * atm_transmittance.pressure_ratio(surface_height)
        if transmittance:
            surface = surface / (atm_transmittance.rayleigh_transmittance(optical_depth, 1 / sun_airmass)
                                 * atm_transmittance.rayleigh_transmittance(optical_depth, 1 / sat_airmass))
        if spherical_albedo:
            surface = surface / (1 + surface / 100 * atm_transmittance.spherical_albedo(optical_depth))
        if redband is not None:
            surface = refl - _bright_blend_weight(redband) * (refl - surface)
        return surface.astype(refl.dtype, copy=False)

    @staticmethod
    def _relax_rayleigh_refl_correction_where_cloudy(redband, rayleigh_refl):
        return np.where(redband < 20., rayleigh_refl,
                        (1 - (redband - 20) / 80) * rayleigh_refl)

    @staticmethod
    def reduce_rayleigh_highzenith(zenith, rayref, thresh_zen, maxzen, strength):
        """Reduce the Rayleigh correction amount at high zenith angles.

        This linearly scales the Rayleigh reflectance, `rayref`, for solar or satellite zenith angles, `zenith`,
        above a threshold angle, `thresh_zen`. Between `thresh_zen` and `maxzen` the Rayleigh reflectance will
        be linearly scaled, from one at `thresh_zen` to zero at `maxzen`.
        """
        LOG.info("Reducing Rayleigh effect at high zenith angles.")
        factor = 1. - strength * np.where(zenith < thresh_zen, 0, (zenith - thresh_zen) / (maxzen - thresh_zen))
        # For low zenith factor can be greater than one, so we need to clip it into a sensible range.
        factor = np.clip(factor, 0, 1)
        return rayref * factor


def _get_airmass(zenith, given_airmass, airmass, max_zenith):
    """Get the air mass that was given, or else compute it from the zenith angle in degrees.

    The plane-parallel air mass is limited to its value at ``max_zenith``
    degrees, and taken at zenith for invalid (NaN) angles, as
    :meth:`Rayleigh.get_reflectance` does.

    """
    if given_airmass is not None:
        return given_airmass
    if airmass == "plane":
        zenith = np.clip(np.nan_to_num(zenith), 0, max_zenith)
    return AIRMASS_FUNCTIONS[airmass](np.cos(np.deg2rad(zenith)))


def _bright_blend_weight(redband):
    """Get the weight of the correction, going from one at 20 % to zero at 100 % reflectance in the red band."""
    return np.clip(1 - (redband - 20) / 80, 0, 1)


def _as_one_array_type(**arrays):
    """Make dask arrays of all the arrays if one of them is a dask array, with the chunks of the first dask array.

    Scalars and None are left alone.

    """
    dask_arrays = [arr for arr in arrays.values() if da is not None and isinstance(arr, da.Array)]
    if not dask_arrays:
        return arrays
    chunks = dask_arrays[0].chunks
    res = {}
    for name, arr in arrays.items():
        if isinstance(arr, da.Array):
            arr = arr.rechunk(chunks)
        elif isinstance(arr, np.ndarray) and arr.ndim > 0:
            arr = da.from_array(arr, chunks=chunks)
        res[name] = arr
    return res


def _call_on_blocks(func, first, *args, **kwargs):
    """Call a function on the blocks of dask arrays, or directly on other arrays.

    The result has the chunks of the first argument, and the dtype that the
    function gets as an ``out_dtype`` keyword argument or else that of the first
    argument.

    """
    if da is None or not isinstance(first, da.Array):
        return func(first, *args, **kwargs)
    dtype = kwargs.get("out_dtype", first.dtype)
    return da.map_blocks(func, first, *args, **kwargs,
                         meta=np.array((), dtype=dtype), dtype=dtype, chunks=first.chunks)


def _get_configured_lut_filename(aerosol_type, atm_type):
    """Get the LUT file that the ``rayleigh_lut_files`` configuration option gives for an aerosol type/atmosphere."""
    atmosphere_files = (get_config().get(LUT_FILES_CONFIG_OPTION) or {}).get(aerosol_type) or {}
    for atmosphere, lut_filename in atmosphere_files.items():
        if atmosphere.replace(' ', '_') == atm_type.replace(' ', '_'):
            return lut_filename
    return None


def normalize_sensor(platform_name: str, sensor: str) -> str:
    """Check sensor belongs to platform and is consistently named."""
    instr = INSTRUMENTS.get(platform_name, sensor)
    if instr != sensor:
        if isinstance(instr, list):
            if sensor not in instr:
                raise ValueError("This satellite has multiple sensors, you must explicitly state which to use.")
        else:
            sensor = instr
            LOG.warning(f"Inconsistent sensor/satellite input - sensor set to {sensor}")

    return sensor.replace("/", "")


def _get_rsr_wavelength_from_band_name(platform_name, sensor, band_name):
    wvl, resp = _get_rsr_from_band_name(platform_name, sensor, band_name)
    cwvl = get_central_wave(wvl, resp, weight=1. / wvl**4)
    return cwvl


def _get_rsr_from_band_name(platform_name, sensor, band_name):
    """Get the wavelengths in micrometers and the relative spectral response of a band."""
    try:
        rsr = RelativeSpectralResponse(platform_name, sensor)
    except OSError:
        LOG.exception(
            "No spectral responses for this platform and sensor: %s %s", platform_name, sensor)
        msg = ("Can't get effective wavelength for band %s on platform %s and sensor %s" %
               (str(band_name), platform_name, sensor))
        raise KeyError(msg)

    return rsr.rsr[band_name]['det-1']['wavelength'], rsr.rsr[band_name]['det-1']['response']


@functools.lru_cache(maxsize=1)
def _get_solar_irradiance_spectrum():
    """Get the wavelengths in micrometers and the irradiances of the solar spectrum."""
    solar = SolarIrradianceSpectrum()
    return solar.wavelength, solar.irradiance


def _get_wavelength_adjusted_lut_rayleigh_reflectance(lut_filename: Path, wvl: float) -> np.ndarray:
    if not lut_filename.is_file():
        raise FileNotFoundError(
            f"pyspectral file for Rayleigh scattering correction does not exist! Filename = {lut_filename}")

    with h5py.File(lut_filename, 'r') as h5f:
        rayleigh_refl = h5f["reflectance"]
        wvl_coord = h5f["wavelengths"][:]
        if not wvl_coord.min() < wvl < wvl_coord.max():
            raise ValueError("Wavelength out of range for available LUT wavelengths")
        wavelength_index, wavelength_factor = _get_wavelength_index_and_factor(wvl_coord, wvl)
        raylwvl = (wavelength_factor * rayleigh_refl[wavelength_index - 1, :, :, :] +
                   (1 - wavelength_factor) * rayleigh_refl[wavelength_index, :, :, :])
    return raylwvl


def _get_wavelength_index_and_factor(wvl_coord, wvl):
    wavelength_index = np.searchsorted(wvl_coord, wvl)
    wvl1 = wvl_coord[wavelength_index - 1]
    wvl2 = wvl_coord[wavelength_index]
    wavelength_factor = (wvl2 - wvl) / (wvl2 - wvl1)
    return wavelength_index, wavelength_factor


def get_reflectance_lut_from_file(lut_filename):
    """Get reflectance LUT.

    Read the Look-Up Tables from file with reflectances as a function of
    wavelength, satellite zenith secant, azimuth difference angle, and sun
    zenith secant.

    """
    with h5py.File(lut_filename, 'r') as h5f:
        azidiff = h5f['azimuth_difference']
        satellite_zenith_secant = h5f['satellite_zenith_secant']
        sun_zenith_secant = h5f['sun_zenith_secant']

        # load all of the data we are going to use in to memory
        azidiff = azidiff[:]
        satellite_zenith_secant = satellite_zenith_secant[:]
        sun_zenith_secant = sun_zenith_secant[:]

    return azidiff, satellite_zenith_secant, sun_zenith_secant


def lut_has_angle_axes(lut_filename):
    """Tell whether a LUT file is in the format with zenith angle axes and an un-normalised path reflectance.

    The alternative is the original format, with zenith secant axes and a
    path reflectance normalised by the cosine of the sun zenith angle.

    """
    with h5py.File(lut_filename, 'r') as h5f:
        return 'sun_zenith_angle' in h5f


def get_path_reflectance_lut_axes_from_file(lut_filename):
    """Get the axes of a LUT in the angle format.

    Returns the azimuth difference angles, the satellite zenith angles and
    the sun zenith angles, all in degrees, like
    :func:`get_reflectance_lut_from_file` returns the azimuth difference and
    the zenith secants of a LUT in the original format.

    """
    with h5py.File(lut_filename, 'r') as h5f:
        azidiff = h5f['azimuth_difference'][:]
        satellite_zenith_angle = h5f['satellite_zenith_angle'][:]
        sun_zenith_angle = h5f['sun_zenith_angle'][:]

    return azidiff, satellite_zenith_angle, sun_zenith_angle


def check_and_download(dry_run=False, aerosol_types=None):
    """Download atm correction LUT tables if they are not up-to-date already.

    Do a check for the version of the atmospheric correction LUTs and attempt
    downloading only if needed.

    """
    aerosol_types = aerosol_types or AEROSOL_TYPES
    needed_aerosol_types = []
    for aerosol_type in aerosol_types:
        atmcorr = RayleighConfigBaseClass(aerosol_type)
        if atmcorr.lutfiles_version_uptodate:
            LOG.info("Atm correction LUTs, for aerosol distribution %s, already the latest!",
                     aerosol_type)
        else:
            needed_aerosol_types.append(aerosol_type)

    # Download
    if needed_aerosol_types:
        download_luts(aerosol_types=needed_aerosol_types, dry_run=dry_run)


#: Version of the LUT file format with zenith angle axes and an un-normalised path reflectance
ANGLE_LUT_FORMAT_VERSION = "2.0"


def convert_lut_to_angle_format(secant_lut_filename, angle_lut_filename, max_abs_secant=1.e6, angle_decimals=None):
    """Convert a LUT with zenith secant axes to the format with zenith angle axes.

    The original LUT format stores the path reflectance divided by the cosine
    of the sun zenith angle (the plane-parallel air mass normalisation) as a
    function of the secants of the sun and the satellite zenith angles. That
    can't describe the path reflectance around the terminator: the secant and
    the normalised reflectance are singular at a sun zenith angle of 90
    degrees and negative beyond it. The path reflectance itself is finite and
    smooth there, so this stores it without normalisation, as a function of
    the zenith angles:

    * zenith angle = arccos(1 / secant), also for the negative secants of sun
      zenith angles above 90 degrees,
    * path reflectance = normalised reflectance / sun zenith secant.

    Rows where the sun zenith secant is not finite or larger in magnitude than
    ``max_abs_secant`` (the row at 90 degrees) can't be converted that way.
    They are rebuilt by linear interpolation in sun zenith angle between the
    neighbouring usable rows, and logged. Negative path reflectances are set
    to zero. The axes are sorted to be increasing in angle.

    Args:
        secant_lut_filename: LUT file to convert.
        angle_lut_filename: LUT file to create.
        max_abs_secant: Largest magnitude of the sun zenith secant for which
            a row is trusted.
        angle_decimals: Number of decimals to round the zenith angles to.
            Useful when the secants were stored in single precision, which
            turns e.g. 5 degrees into 4.99999 degrees. Not rounded by default.

    """
    with h5py.File(secant_lut_filename, "r") as h5f:
        dtype = h5f["reflectance"].dtype
        refl_attrs = dict(h5f["reflectance"].attrs)
        reflectance = h5f["reflectance"][:].astype(np.float64)
        sun_secant = h5f["sun_zenith_secant"][:].astype(np.float64)
        sat_secant = h5f["satellite_zenith_secant"][:].astype(np.float64)
        azidiff = h5f["azimuth_difference"][:]
        wavelengths = h5f["wavelengths"][:]

    sun_zenith = _secant_to_angle(sun_secant, angle_decimals)
    sat_zenith = _secant_to_angle(sat_secant, angle_decimals)
    usable = np.isfinite(sun_secant) & (np.abs(sun_secant) <= max_abs_secant)
    with np.errstate(invalid="ignore", over="ignore"):
        path_refl = reflectance / sun_secant[np.newaxis, :, np.newaxis, np.newaxis]

    sun_order = np.argsort(sun_zenith)
    sun_zenith, usable, path_refl = sun_zenith[sun_order], usable[sun_order], path_refl[:, sun_order]
    sat_order = np.argsort(sat_zenith)
    sat_zenith, path_refl = sat_zenith[sat_order], path_refl[..., sat_order]
    _check_strictly_increasing(sun_zenith, "sun zenith angles")
    _check_strictly_increasing(sat_zenith, "satellite zenith angles")

    path_refl = _rebuild_unusable_sun_zenith_rows(path_refl, sun_zenith, usable)
    if not np.isfinite(path_refl).all():
        raise ValueError(f"Can't convert {secant_lut_filename}: non-finite reflectances outside the rebuilt rows.")
    path_refl = np.clip(path_refl, 0, None)

    refl_attrs.update({
        "1-axis": "wavelength",
        "2-axis": "sun zenith angle",
        "3-axis": "azimuth difference angle",
        "4-axis": "satellite zenith angle",
        "info": ("Un-normalised path reflectance (fraction) as a function of wavelength, sun zenith angle, "
                 "azimuth difference angle and satellite zenith angle"),
    })
    with h5py.File(angle_lut_filename, "w") as h5f:
        h5f.attrs["format_version"] = ANGLE_LUT_FORMAT_VERSION
        h5f.attrs["path_normalization"] = "none"
        h5f.attrs["source"] = f"Converted from {Path(secant_lut_filename).name} by pyspectral"
        h5f.attrs["description"] = (
            "Atmospheric path reflectance as a fraction, not normalised by any air mass: it is the reflectance "
            "relative to the solar irradiance on a surface perpendicular to the sun's rays. Multiply by the air "
            "mass used to normalise the observations to get the correction. Sun zenith angle rows listed in "
            "rebuilt_sun_zenith_angles were interpolated linearly in angle from their neighbours.")
        h5f.attrs["rebuilt_sun_zenith_angles"] = sun_zenith[~usable]
        h5f.create_dataset("wavelengths", data=wavelengths.astype(dtype))
        h5f.create_dataset("sun_zenith_angle", data=sun_zenith.astype(dtype)).attrs["units"] = "degrees"
        h5f.create_dataset("azimuth_difference", data=azidiff.astype(dtype)).attrs["units"] = "degrees"
        h5f.create_dataset("satellite_zenith_angle", data=sat_zenith.astype(dtype)).attrs["units"] = "degrees"
        refl = h5f.create_dataset("reflectance", data=path_refl.astype(dtype))
        refl.attrs.update(refl_attrs)


def _secant_to_angle(secant, decimals=None):
    """Get the zenith angle in degrees from its secant, which is negative above 90 degrees."""
    with np.errstate(divide="ignore"):
        angle = np.rad2deg(np.arccos(1. / secant))
    if decimals is not None:
        angle = np.round(angle, decimals)
    return angle


def _check_strictly_increasing(coordinate, name):
    if not (np.isfinite(coordinate).all() and (np.diff(coordinate) > 0).all()):
        raise ValueError(f"The {name} of a Rayleigh LUT must be finite and distinct, got {coordinate}")


def _rebuild_unusable_sun_zenith_rows(path_refl, sun_zenith, usable):
    """Interpolate the unusable sun zenith angle rows linearly in angle from the nearest usable rows."""
    usable_idx = np.flatnonzero(usable)
    for row in np.flatnonzero(~usable):
        below = usable_idx[usable_idx < row]
        above = usable_idx[usable_idx > row]
        if below.size == 0 or above.size == 0:
            raise ValueError(f"Can't rebuild the LUT row at sun zenith angle {sun_zenith[row]}: "
                             "it has no usable neighbours on both sides.")
        lower, upper = below[-1], above[0]
        weight = (sun_zenith[row] - sun_zenith[lower]) / (sun_zenith[upper] - sun_zenith[lower])
        path_refl[:, row] = (1 - weight) * path_refl[:, lower] + weight * path_refl[:, upper]
        LOG.info("Sun zenith angle row at %g degrees rebuilt by interpolation between %g and %g degrees",
                 sun_zenith[row], sun_zenith[lower], sun_zenith[upper])
    return path_refl
