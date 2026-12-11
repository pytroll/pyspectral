"""Unittest for the rayleigh correction utilities."""
import contextlib
import os
import unittest
from pathlib import Path
from typing import Iterator
from unittest.mock import patch

import dask.array as da
import numpy as np
import pytest

from pyspectral import atm_transmittance as atm
from pyspectral import rayleigh
from pyspectral.tests.data import (
    TEST_RAYLEIGH_AZID_COORD,
    TEST_RAYLEIGH_LUT,
    TEST_RAYLEIGH_SATZ_COORD,
    TEST_RAYLEIGH_SUNZ_COORD,
    TEST_RAYLEIGH_WVL_COORD,
)

TEST_RAYLEIGH_RESULT1 = np.array([10.339923,    8.64748], dtype='float32')
TEST_RAYLEIGH_RESULT2 = np.array([9.653559, 8.464997], dtype='float32')
TEST_RAYLEIGH_RESULT3 = np.array([5.488729, 8.533125], dtype='float32')
TEST_RAYLEIGH_RESULT4 = np.array([0.0,    8.64748], dtype='float32')
TEST_RAYLEIGH_RESULT5 = np.array([9.653559, np.nan], dtype='float32')
TEST_RAYLEIGH_RESULT_R1 = np.array([16.66666667, 20.83333333, 25.], dtype='float32')
TEST_RAYLEIGH_RESULT_R2 = np.array([0., 6.25, 12.5], dtype='float32')

TEST_ZENITH_ANGLES_RESULTS = np.array([68.67631374, 68.67631374, 32., 0.])


class RelativeSpectralResponseTestData:
    """Create the class instance to hold the RSR test data."""

    def __init__(self):
        """Make a test data set of relative spectral responses."""
        self.rsr = {}
        channel_names = ['ch12', 'ch13', 'ch10', 'ch11', 'ch16', 'ch14',
                         'ch15', 'ch1', 'ch2', 'ch3', 'ch4', 'ch5', 'ch6',
                         'ch7', 'ch8', 'ch9']
        wvl = [9.6372744012936646, 10.407492196078628, 7.3468642293967275,
               8.5926867614178715, 13.280724258676756, 11.239642285822033,
               12.380741429961382, 0.47063607733748003, 0.5099976405799187,
               0.63914891611559055, 0.85668832355426627, 1.6100814361999056,
               2.2568056299864101, 3.8853663735353847, 6.2428987228916233,
               6.9411756334211789]
        ch3_wvl = np.array([0.55518544, 0.56779468, 0.58099002, 0.59481323, 0.60931027,
                            0.62453163, 0.64053291, 0.65737575, 0.67512828, 0.69386619,
                            0.71367401])
        ch3_resp = np.array([2.61000005e-05, 1.07899999e-04, 3.26119992e-03,
                             2.90650606e-01, 9.02460396e-01, 9.60878074e-01,
                             9.97266889e-01, 9.94823873e-01, 7.18220174e-01,
                             8.31819978e-03, 9.34999989e-05])

        idx = 0
        for chname in channel_names:
            self.rsr[chname] = {'det-1': {}}
            self.rsr[chname]['det-1']['central_wavelength'] = wvl[idx]
            idx = idx + 1

        chname = 'ch3'
        self.rsr[chname]['det-1']['wavelength'] = ch3_wvl
        self.rsr[chname]['det-1']['response'] = ch3_resp


@pytest.fixture(scope="module")
def rayleigh_lut_dir(tmp_path_factory) -> Iterator[Path]:
    """Get directory for fake LUTs that will be deleted after usage."""
    import shutil

    rayleigh_dir = tmp_path_factory.mktemp("pyspectral_fake_rayleigh_luts_")
    yield rayleigh_dir
    shutil.rmtree(rayleigh_dir, ignore_errors=True)


@pytest.fixture(scope="module")
def fake_lut_hdf5(rayleigh_lut_dir):
    """Create a fake LUT HDF5 file and necessary mocks to use it."""
    from pyspectral.testing import mock_rayleigh_luts

    rayl_data = {
        "reflectance": TEST_RAYLEIGH_LUT,
        "wavelengths": TEST_RAYLEIGH_WVL_COORD,
        "azimuth_difference": TEST_RAYLEIGH_AZID_COORD,
        "sun_zenith_secant": TEST_RAYLEIGH_SUNZ_COORD,
        "satellite_zenith_secant": TEST_RAYLEIGH_SATZ_COORD,
    }
    with mock_rayleigh_luts(rayleigh_dir=rayleigh_lut_dir,
                            lut_data=rayl_data,
                            aerosol_types=("marine_clean_aerosol",),
                            atmospheres=("midlatitude_summer", "subarctic_winter", "tropical", "us-standard"),
                            ):
        yield


@pytest.fixture(scope="module")
def fake_config_path(tmp_path_factory, rayleigh_lut_dir):
    """Create a custom config YAML on disk for this module's tests."""
    from pyspectral.testing import create_pyspectral_config_file

    config_path = tmp_path_factory.mktemp("pyspectral_fake_configs_") / "pyspectral.yaml"
    fake_config = {
        "rsr_dir": str(rayleigh_lut_dir),
        "rayleigh_dir": str(rayleigh_lut_dir),
        "download_from_internet": False,
    }
    create_pyspectral_config_file(config_path, fake_config)
    yield config_path


@pytest.fixture(scope="function")
def override_rayleigh_luts(fake_config_path, fake_lut_hdf5):
    """Mock pyspectral config to point to fake LUT directory.

    This fixture is function scoped so the overridden config doesn't have
    side effects for other tests. The rayleigh creation fixture is module
    scoped to avoid re-creating the HDF5 files unnecessarily.

    """
    from pyspectral.testing import override_config

    with override_config(config_path=fake_config_path):
        yield


def _create_rayleigh(platform='NOAA-20', sensor='VIIRS'):
    return rayleigh.Rayleigh(platform, sensor, atmosphere='midlatitude summer')


@contextlib.contextmanager
def mocked_rsr():
    """Mock the RSR class used by the Rayleigh class with fake data."""
    with patch('pyspectral.rayleigh.RelativeSpectralResponse') as mymock:
        instance = mymock.return_value
        instance.rsr = RelativeSpectralResponseTestData().rsr
        instance.unit = '1e-6 m'
        instance.si_scale = 1e-6
        yield mymock


def _create_dask_array(input_data, dtype):
    return da.from_array(np.array(input_data, dtype=dtype))


class TestRayleighDask:
    """Class for testing pyspectral.rayleigh - with dask-arrays as input."""

    def test_dask_clipping_angles_with_nans(self):
        """Test the clipping of angles outside coordinate range - with nan's in input."""
        from pyspectral.rayleigh import _clip_angles_inside_coordinate_range
        zenith_angle = da.array([79., 69., 32., np.nan])
        result = _clip_angles_inside_coordinate_range(zenith_angle, 2.75)
        np.testing.assert_allclose(result, TEST_ZENITH_ANGLES_RESULTS)

    def test_get_reflectance_dask_redband_outside_clip(self, override_rayleigh_luts):
        """Test getting the reflectance correction with dask inputs - using red band reflections outside 20-100."""
        sun_zenith = da.array([67., 32.])
        sat_zenith = da.array([45., 18.])
        azidiff = da.array([150., 110.])
        redband_refl = da.array([108., -0.5])
        viirs_rayl = _create_rayleigh()
        with mocked_rsr():
            refl_corr = viirs_rayl.get_reflectance(sun_zenith, sat_zenith, azidiff, 'ch3', redband_refl)
        np.testing.assert_allclose(refl_corr, TEST_RAYLEIGH_RESULT4)
        assert isinstance(refl_corr, da.Array)

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("use_dask", [False, True])
    @pytest.mark.parametrize(
        ("input_data", "exp_result"),
        [
            (([67.0, 32.0], [45.0, 18.0], [150.0, 110.0], [14.0, 5.0]), TEST_RAYLEIGH_RESULT1),
            (([60.0, 20.0], [49.0, 26.0], [140.0, 130.0], [12.0, 8.0]), TEST_RAYLEIGH_RESULT2),
        ]
    )
    def test_get_reflectance(self, override_rayleigh_luts, dtype, use_dask, input_data, exp_result):
        """Test getting the reflectance correction with dask inputs."""
        array_func = np.array if not use_dask else _create_dask_array
        sun_zenith = array_func(input_data[0], dtype=dtype)
        sat_zenith = array_func(input_data[1], dtype=dtype)
        azidiff = array_func(input_data[2], dtype=dtype)
        redband_refl = array_func(input_data[3], dtype=dtype)
        rayl = _create_rayleigh()
        with mocked_rsr():
            refl_corr = rayl.get_reflectance(sun_zenith, sat_zenith, azidiff, 'ch3', redband_refl)

        if use_dask:
            assert isinstance(refl_corr, da.Array)
            refl_corr_np = refl_corr.compute()
            assert refl_corr_np.dtype == refl_corr.dtype  # check that the final numpy array's dtype is equal
            refl_corr = refl_corr_np

        assert isinstance(refl_corr, np.ndarray)
        np.testing.assert_allclose(refl_corr, exp_result.astype(dtype), atol=4.0e-06)
        assert refl_corr.dtype == dtype  # check that the dask array's dtype is equal

    def test_get_reflectance_wvl_outside_range(self, override_rayleigh_luts):
        """Test getting the reflectance correction with wavelength outside correction range."""
        with mocked_rsr() as rsr_obj:
            rsr_obj.side_effect = IOError("No rsr data in pyspectral for this platform and sensor")
            sun_zenith = da.from_array([50., 10.])
            sat_zenith = da.from_array([39., 16.])
            azidiff = da.from_array([170., 110.])
            redband_refl = da.from_array([29., 12.])
            rayl = rayleigh.Rayleigh('UFO', 'unknown', atmosphere='midlatitude summer')

            # we gave a direct wavelength so the RSR object shouldn't be needed
            refl_corr = rayl.get_reflectance(sun_zenith, sat_zenith, azidiff, 1.2, redband_refl)
            np.testing.assert_allclose(refl_corr, 0)
            assert isinstance(refl_corr, da.Array)
            rsr_obj.assert_not_called()


class TestRayleigh:
    """Class for testing pyspectral.rayleigh."""

    def test_get_effective_wavelength_and_band_name_with_floats(self, override_rayleigh_luts):
        """Test getting the effective wavelength."""
        this = rayleigh.Rayleigh('Himawari-8', 'ahi')
        # Only ch3 (~0.63) testdata implemented yet...
        ewl, band_name = this._get_effective_wavelength_and_band_name(0.65)
        np.testing.assert_allclose(ewl, 650)  # 635.6167)
        assert isinstance(band_name, str)

        this = rayleigh.Rayleigh('Himawari-8', 'ahi')
        ewl, band_name = this._get_effective_wavelength_and_band_name(0.7)
        assert ewl == 700.0
        assert isinstance(band_name, str)
        ewl, band_name = this._get_effective_wavelength_and_band_name(0.9)
        assert ewl == 900.0
        assert isinstance(band_name, str)
        ewl, band_name = this._get_effective_wavelength_and_band_name(0.455)
        assert ewl == 455.0
        assert isinstance(band_name, str)

    def test_rayleigh_init(self, override_rayleigh_luts):
        """Test creating the Rayleigh object."""
        with patch('pyspectral.rayleigh.RelativeSpectralResponse') as mymock:
            instance = mymock.return_value
            instance.rsr = RelativeSpectralResponseTestData().rsr

            with pytest.raises(AttributeError):
                rayleigh.Rayleigh('Himawari-8', 'ahi', atmosphere='unknown')

            with pytest.raises(AttributeError):
                rayleigh.Rayleigh('Himawari-8', 'ahi', aerosol_type='unknown')

            this = rayleigh.Rayleigh('Himawari-8', 'ahi', atmosphere='subarctic winter')
            assert os.path.basename(this.reflectance_lut_filename).endswith('subarctic_winter.h5')
            assert this.sensor == 'ahi'

            this = rayleigh.Rayleigh('NOAA-19', 'avhrr/3', atmosphere='tropical')
            assert this.sensor == 'avhrr3'

    def test_clipping_angles_with_nans(self):
        """Test the clipping of angles outside coordinate range - with nan's in input."""
        from pyspectral.rayleigh import _clip_angles_inside_coordinate_range
        zenith_angle = np.array([79., 69., 32., np.nan])
        result = _clip_angles_inside_coordinate_range(zenith_angle, 2.75)
        np.testing.assert_allclose(result, TEST_ZENITH_ANGLES_RESULTS)

    def test_rayleigh_reduction(self, override_rayleigh_luts):
        """Test the code that reduces Rayleigh correction for high zenith angles."""
        # Test the Rayleigh reduction code
        sun_zenith = np.array([70., 65., 60.])
        in_rayleigh = [50, 50, 50]
        # Test case where no reduction is done.
        retv = rayleigh.Rayleigh.reduce_rayleigh_highzenith(sun_zenith, in_rayleigh, 70., 90., 1)
        np.testing.assert_allclose(retv, in_rayleigh)
        # Test case where moderate reduction is performed.
        retv = rayleigh.Rayleigh.reduce_rayleigh_highzenith(sun_zenith, in_rayleigh, 30., 90., 1)
        np.testing.assert_allclose(retv, TEST_RAYLEIGH_RESULT_R1)
        # Test case where extreme reduction is performed.
        retv = rayleigh.Rayleigh.reduce_rayleigh_highzenith(sun_zenith, in_rayleigh, 30., 90., 1.5)
        np.testing.assert_allclose(retv, TEST_RAYLEIGH_RESULT_R2)

    @pytest.mark.parametrize(
        ("platform_name", "sensor"),
        [
            ("FY-4B", "VIIRS"),
            ("FY-4B", "nosensor"),
        ]
    )
    def test_rayleigh_getname_failures(self, platform_name, sensor):
        """Test Rayleigh instrument selection arguments that should fail."""
        from pyspectral.rayleigh import normalize_sensor

        with pytest.raises(ValueError):
            normalize_sensor(platform_name, sensor)

    @pytest.mark.parametrize(
        ("platform_name", "sensor", "exp_name"),
        [
            ("FY-4A", "agri", "agri"),
            ("FY-4B", "agri", "agri"),
            ("FY-4B", "ghi", "ghi"),
            ("Metop-C", "avhrr/3", "avhrr3"),
        ]
    )
    def test_rayleigh_getname(self, platform_name, sensor, exp_name):
        """Test logic for Rayleigh instrument selection."""
        from pyspectral.rayleigh import normalize_sensor

        assert normalize_sensor(platform_name, sensor) == exp_name

    @patch('pyspectral.rayleigh.da', None)
    def test_get_reflectance_redband_outside_clip(self, override_rayleigh_luts):
        """Test getting the reflectance correction - using red band reflections outside 20 to 100."""
        sun_zenith = np.array([67., 32.])
        sat_zenith = np.array([45., 18.])
        azidiff = np.array([150., 110.])
        redband_refl = np.array([100., 20.])
        rayl = _create_rayleigh()
        with mocked_rsr():
            refl_corr1 = rayl.get_reflectance(
                sun_zenith, sat_zenith, azidiff, 'ch3', redband_refl)

        np.testing.assert_allclose(refl_corr1, TEST_RAYLEIGH_RESULT4)

        rng = np.random.default_rng(12345)
        rints_low = rng.integers(low=-10, high=20, size=2).astype('float')
        rints_high = rng.integers(low=100, high=200, size=2).astype('float')

        redband_refl = np.array([rints_high[0], rints_low[0]])
        with mocked_rsr():
            refl_corr2 = rayl.get_reflectance(
                sun_zenith, sat_zenith, azidiff, 'ch3', redband_refl)

        redband_refl = np.array([rints_high[1], rints_low[1]])
        with mocked_rsr():
            refl_corr3 = rayl.get_reflectance(
                sun_zenith, sat_zenith, azidiff, 'ch3', redband_refl)

        assert isinstance(refl_corr1, np.ndarray)
        assert isinstance(refl_corr2, np.ndarray)
        np.testing.assert_allclose(refl_corr1, refl_corr2)
        np.testing.assert_allclose(refl_corr2, refl_corr3)

    @patch('pyspectral.rayleigh.da', None)
    @pytest.mark.parametrize(
        ("sun_zenith", "sat_zenith", "azidiff", "redband_refl", "exp_result"),
        [
            (np.array([67., 32.]), np.array([45., 18.]), np.array([150., 110.]), np.array([14., 5.]),
             TEST_RAYLEIGH_RESULT1),
            (np.array([60., 20.]), np.array([49., 26.]), np.array([140., 130.]), np.array([12., 8.]),
             TEST_RAYLEIGH_RESULT2),
            (np.array([60., 20.]), np.array([49., 26.]), np.array([140., 130.]), np.array([12., np.nan]),
             TEST_RAYLEIGH_RESULT5),
        ]
    )
    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_get_reflectance(self, override_rayleigh_luts, sun_zenith, sat_zenith, azidiff,
                             redband_refl, exp_result, dtype):
        """Test getting the reflectance correction."""
        rayl = _create_rayleigh()
        with mocked_rsr():
            refl_corr = rayl.get_reflectance(
                sun_zenith.astype(dtype),
                sat_zenith.astype(dtype),
                azidiff.astype(dtype),
                'ch3',
                redband_refl.astype(dtype))
        assert isinstance(refl_corr, np.ndarray)
        np.testing.assert_allclose(refl_corr, exp_result.astype(dtype), atol=4.0e-06)

    @patch('pyspectral.rayleigh.da', None)
    def test_get_reflectance_no_rsr(self, override_rayleigh_luts):
        """Test getting the reflectance correction, simulating that we have no RSR data."""
        with mocked_rsr() as rsr_obj:
            rsr_obj.side_effect = IOError("No rsr data in pyspectral for this platform and sensor")
            sun_zenith = np.array([50., 10.])
            sat_zenith = np.array([39., 16.])
            azidiff = np.array([170., 110.])
            redband_refl = np.array([29., 12.])
            ufo = rayleigh.Rayleigh('UFO', 'unknown', atmosphere='midlatitude summer')
            with pytest.raises(KeyError):
                ufo.get_reflectance(sun_zenith, sat_zenith, azidiff, 'ch3', redband_refl)

    @patch('pyspectral.rayleigh.da', None)
    def test_get_reflectance_float_wavelength(self, override_rayleigh_luts):
        """Test getting the reflectance correction."""
        with mocked_rsr() as rsr_obj:
            rsr_obj.side_effect = IOError("No rsr data in pyspectral for this platform and sensor")
            sun_zenith = np.array([50., 10.])
            sat_zenith = np.array([39., 16.])
            azidiff = np.array([170., 110.])
            redband_refl = np.array([29., 12.])
            rayl = rayleigh.Rayleigh('UFO', 'unknown', atmosphere='midlatitude summer')

            # we gave a direct wavelength so the RSR object shouldn't be needed
            refl_corr = rayl.get_reflectance(sun_zenith, sat_zenith, azidiff, 0.634, redband_refl)
            np.testing.assert_allclose(refl_corr, TEST_RAYLEIGH_RESULT3)
            assert isinstance(refl_corr, np.ndarray)
            rsr_obj.assert_not_called()

    @patch('pyspectral.rayleigh.da', None)
    def test_get_reflectance_wvl_outside_range(self, override_rayleigh_luts):
        """Test getting the reflectance correction with wavelength outside correction range."""
        with mocked_rsr() as rsr_obj:
            rsr_obj.side_effect = IOError("No rsr data in pyspectral for this platform and sensor")
            sun_zenith = np.array([50., 10.])
            sat_zenith = np.array([39., 16.])
            azidiff = np.array([170., 110.])
            redband_refl = np.array([29., 12.])
            rayl = rayleigh.Rayleigh('UFO', 'unknown', atmosphere='midlatitude summer')

            # we gave a direct wavelength so the RSR object shouldn't be needed
            refl_corr = rayl.get_reflectance(sun_zenith, sat_zenith, azidiff, 1.2, redband_refl)
            np.testing.assert_allclose(refl_corr, 0)
            assert isinstance(refl_corr, np.ndarray)
            rsr_obj.assert_not_called()

    def test_get_reflectance_no_lut(self, override_rayleigh_luts):
        """Test that missing a LUT causes an exception.."""
        ryl = rayleigh.Rayleigh('UFO', 'unknown', atmosphere='subarctic summer')

        with pytest.raises(FileNotFoundError):
            ryl.get_reflectance(
                np.zeros((5, 5), dtype=np.float64),
                np.zeros((5, 5), dtype=np.float64),
                np.zeros((5, 5), dtype=np.float64),
                0.64)


@pytest.mark.parametrize(
    ("version", "exp_download"),
    [
        (True, False),
        ("v0.0.0", True),
        (False, True),
    ],
)
def test_check_and_download(tmp_path, version, exp_download):
    """Test that check_and_download only downloads when necessary."""
    from pyspectral.rayleigh import check_and_download
    from pyspectral.testing import mock_rayleigh

    with mock_rayleigh(rayleigh_dir=tmp_path, existing_version=version), \
            unittest.mock.patch("pyspectral.rayleigh.download_luts") as download:
        check_and_download()
        if exp_download:
            download.assert_called()
        else:
            download.assert_not_called()


# Synthetic LUTs, small enough to write to a temporary directory in every test.

SYNTH_WAVELENGTHS = np.array([400., 500., 600.])
SYNTH_AZIMUTHS = np.array([0., 60., 120., 180.])


def _synthetic_normalised_reflectance(sun_secants, sat_secants):
    """Make a smooth 1/cos-normalised reflectance (fraction) on a secant grid."""
    wvl = SYNTH_WAVELENGTHS[:, None, None, None]
    sun = np.asarray(sun_secants)[None, :, None, None]
    azi = SYNTH_AZIMUTHS[None, None, :, None]
    sat = np.asarray(sat_secants)[None, None, None, :]
    return (400. / wvl) ** 4 * (0.05 + 0.01 * np.log(sun) + 0.0001 * azi + 0.02 * sat)


def _write_secant_lut(path, sun_secants, sat_secants, reflectance, dtype=np.float64):
    """Write a LUT in the original format: secant axes and a 1/cos-normalised reflectance."""
    import h5py

    with h5py.File(path, "w") as h5f:
        h5f["wavelengths"] = SYNTH_WAVELENGTHS.astype(dtype)
        h5f["sun_zenith_secant"] = np.asarray(sun_secants, dtype=dtype)
        h5f["azimuth_difference"] = SYNTH_AZIMUTHS.astype(dtype)
        h5f["satellite_zenith_secant"] = np.asarray(sat_secants, dtype=dtype)
        refl = h5f.create_dataset("reflectance", data=np.asarray(reflectance, dtype=dtype))
        refl.attrs["atmosphere"] = "us-standard"


@contextlib.contextmanager
def _rayleigh_with_lut_dir(rayleigh_dir, **kwargs):
    """Get a Rayleigh object reading ``<rayleigh_dir>/rayleigh_only/rayleigh_lut_us-standard.h5``."""
    from pyspectral.testing import override_config

    config = {"rsr_dir": str(rayleigh_dir), "rayleigh_dir": str(rayleigh_dir), "download_from_internet": False}
    with override_config(config):
        yield rayleigh.Rayleigh("UFO", "ufo", atmosphere="us-standard", aerosol_type="rayleigh_only", **kwargs)


def _lut_path(rayleigh_dir):
    lut_dir = rayleigh_dir / "rayleigh_only"
    lut_dir.mkdir(parents=True, exist_ok=True)
    return lut_dir / "rayleigh_lut_us-standard.h5"


def _legacy_reflectance(lut_path, sun_zenith, sat_zenith, azidiff, wavelength_index, dtype):
    """Compute the reflectance the way pyspectral did before the angle-axis LUTs existed."""
    import h5py
    from geotiepoints.multilinear import MultilinearInterpolator

    with h5py.File(lut_path, "r") as h5f:
        sun_sec = h5f["sun_zenith_secant"][:].astype(dtype)
        sat_sec = h5f["satellite_zenith_secant"][:].astype(dtype)
        azi = h5f["azimuth_difference"][:].astype(dtype)
        refl = h5f["reflectance"][wavelength_index].astype(dtype)
    sun_zenith = np.clip(np.nan_to_num(sun_zenith), 0, np.rad2deg(np.arccos(1. / sun_sec.max())))
    sat_zenith = np.clip(np.nan_to_num(sat_zenith), 0, np.rad2deg(np.arccos(1. / sat_sec.max())))
    minterp = MultilinearInterpolator([sun_sec[0], azi[0], sat_sec[0]], [sun_sec[-1], azi[-1], sat_sec[-1]],
                                      [len(sun_sec), len(azi), len(sat_sec)], dtype=dtype)
    minterp.set_values(np.atleast_2d(refl.ravel()))
    res = minterp(np.vstack((1. / np.cos(np.deg2rad(sun_zenith)), 180 - azidiff, 1. / np.cos(np.deg2rad(sat_zenith)))))
    res *= 100
    return np.clip(res.reshape(sun_zenith.shape), 0, 100)


class TestSecantLUT:
    """Test that LUTs in the original secant format keep giving the results they always gave."""

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("use_dask", [False, True])
    def test_get_reflectance_is_unchanged(self, tmp_path, dtype, use_dask):
        """Test that get_reflectance is bit-identical to the original implementation."""
        sun_secants = np.linspace(1., 24.75, 20)
        sat_secants = np.linspace(1., 3., 5)
        lut_path = _lut_path(tmp_path)
        _write_secant_lut(lut_path, sun_secants, sat_secants,
                          _synthetic_normalised_reflectance(sun_secants, sat_secants))
        rng = np.random.default_rng(0)
        sun_zenith = rng.uniform(0, 100, 500).astype(dtype)
        sun_zenith[::50] = np.nan
        sat_zenith = rng.uniform(0, 90, 500).astype(dtype)
        azidiff = rng.uniform(0, 180, 500).astype(dtype)
        expected = _legacy_reflectance(lut_path, sun_zenith, sat_zenith, azidiff, 1, dtype)

        args = [sun_zenith, sat_zenith, azidiff]
        if use_dask:
            args = [da.from_array(arr, chunks=200) for arr in args]
        with _rayleigh_with_lut_dir(tmp_path) as rayl:
            res = rayl.get_reflectance(*args, 0.5)

        assert isinstance(res, da.Array if use_dask else np.ndarray)
        res = np.asarray(res)
        assert res.dtype == dtype
        np.testing.assert_array_equal(res, expected)


SYNTH_SUN_ANGLES = np.array([0., 60., 85., 89., 90., 91., 95.])
SYNTH_SAT_ANGLES = np.array([0., 60., 80.])
#: The secant of 90 degrees as a float32 LUT from libRadtran stores it
SECANT_AT_90 = 1.63312395e16


def _secants(angles):
    secants = 1. / np.cos(np.deg2rad(angles))
    secants[angles == 90.] = SECANT_AT_90
    return secants


def _synthetic_path_reflectance(sun_angles, sat_angles):
    """Make a smooth un-normalised path reflectance (fraction) reaching zero at a sun zenith angle of 95 degrees."""
    wvl = SYNTH_WAVELENGTHS[:, None, None, None]
    sun = np.asarray(sun_angles)[None, :, None, None]
    azi = SYNTH_AZIMUTHS[None, None, :, None]
    sat = np.asarray(sat_angles)[None, None, None, :]
    return (400. / wvl) ** 4 * (95. - sun) / 95. * (0.05 + 0.0001 * azi + 0.001 * sat)


def _write_synthetic_twilight_secant_lut(path, dtype=np.float64):
    """Write a secant LUT going beyond the terminator, with an unusable row at 90 degrees.

    Returns the un-normalised path reflectance that the LUT was made from.

    """
    path_refl = _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_SAT_ANGLES)
    sun_secants = _secants(SYNTH_SUN_ANGLES)
    reflectance = path_refl * sun_secants[None, :, None, None]
    reflectance[:, 4] = 1.e13
    reflectance[1, 4] = 0.
    _write_secant_lut(path, sun_secants, _secants(SYNTH_SAT_ANGLES), reflectance, dtype=dtype)
    return path_refl


def _read_lut(path):
    import h5py

    with h5py.File(path, "r") as h5f:
        content = {name: dset[:] for name, dset in h5f.items()}
        content["attrs"] = dict(h5f.attrs)
        content["reflectance_attrs"] = dict(h5f["reflectance"].attrs)
    return content


class TestConvertLUTToAngleFormat:
    """Test converting a secant-axis LUT to the angle-axis format."""

    def test_axes_are_angles(self, tmp_path):
        """Test that the secants are converted to angles, also beyond 90 degrees."""
        _write_synthetic_twilight_secant_lut(tmp_path / "secant.h5")
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        lut = _read_lut(tmp_path / "angle.h5")
        np.testing.assert_allclose(lut["sun_zenith_angle"], SYNTH_SUN_ANGLES, rtol=0, atol=1e-10)
        np.testing.assert_allclose(lut["satellite_zenith_angle"], SYNTH_SAT_ANGLES, rtol=0, atol=1e-10)
        np.testing.assert_array_equal(lut["azimuth_difference"], SYNTH_AZIMUTHS)
        np.testing.assert_array_equal(lut["wavelengths"], SYNTH_WAVELENGTHS)
        assert "sun_zenith_secant" not in lut
        assert "satellite_zenith_secant" not in lut

    def test_path_is_not_normalised(self, tmp_path):
        """Test that the stored path reflectance is the reflectance divided by the secant."""
        path_refl = _write_synthetic_twilight_secant_lut(tmp_path / "secant.h5")
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        lut = _read_lut(tmp_path / "angle.h5")
        good_rows = [0, 1, 2, 3, 5, 6]
        np.testing.assert_allclose(lut["reflectance"][:, good_rows], path_refl[:, good_rows], rtol=1e-12, atol=1e-15)
        assert lut["attrs"]["format_version"] == "2.0"
        assert lut["attrs"]["path_normalization"] == "none"
        assert "secant.h5" in lut["attrs"]["source"]
        assert lut["reflectance_attrs"]["atmosphere"] == "us-standard"
        assert lut["reflectance_attrs"]["2-axis"] == "sun zenith angle"
        assert lut["reflectance_attrs"]["4-axis"] == "satellite zenith angle"

    def test_unusable_row_is_rebuilt(self, tmp_path, caplog):
        """Test that the row with a huge secant is interpolated from its neighbours in angle."""
        path_refl = _write_synthetic_twilight_secant_lut(tmp_path / "secant.h5")
        with caplog.at_level("INFO"):
            rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        lut = _read_lut(tmp_path / "angle.h5")
        refl = lut["reflectance"]
        np.testing.assert_allclose(refl[:, 4], (path_refl[:, 3] + path_refl[:, 5]) / 2, rtol=1e-12)
        assert np.isfinite(refl).all()
        assert (refl >= 0).all()
        np.testing.assert_array_equal(lut["attrs"]["rebuilt_sun_zenith_angles"], [90.])
        assert "90" in caplog.text
        assert "rebuilt" in caplog.text

    def test_unusable_rows_are_rebuilt_with_uneven_neighbours(self, tmp_path):
        """Test the interpolation weights of a rebuilt row and that infinite secants are handled."""
        sun_angles = np.array([0., 80., 90., 92.])
        path_refl = _synthetic_path_reflectance(sun_angles, SYNTH_SAT_ANGLES)
        sun_secants = _secants(sun_angles)
        sun_secants[2] = np.inf
        reflectance = path_refl * sun_secants[None, :, None, None]
        reflectance[:, 2] = np.nan
        _write_secant_lut(tmp_path / "secant.h5", sun_secants, _secants(SYNTH_SAT_ANGLES), reflectance)
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        lut = _read_lut(tmp_path / "angle.h5")
        np.testing.assert_allclose(lut["sun_zenith_angle"], sun_angles, rtol=0, atol=1e-10)
        expected = path_refl[:, 1] + (path_refl[:, 3] - path_refl[:, 1]) * 10. / 12.
        np.testing.assert_allclose(lut["reflectance"][:, 2], expected, rtol=1e-12)

    def test_negative_values_are_set_to_zero(self, tmp_path):
        """Test that the path reflectance is never negative."""
        sun_secants = _secants(SYNTH_SUN_ANGLES)
        reflectance = _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_SAT_ANGLES) * sun_secants[None, :, None, None]
        reflectance[0, 5, 0, 0] = 1.e-3  # a negative secant makes this a negative path reflectance
        _write_secant_lut(tmp_path / "secant.h5", sun_secants, _secants(SYNTH_SAT_ANGLES), reflectance)
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        refl = _read_lut(tmp_path / "angle.h5")["reflectance"]
        assert refl[0, 5, 0, 0] == 0
        assert (refl >= 0).all()

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_dtype_is_preserved(self, tmp_path, dtype):
        """Test that the converted LUT has the dtype of the original."""
        _write_synthetic_twilight_secant_lut(tmp_path / "secant.h5", dtype=dtype)
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        lut = _read_lut(tmp_path / "angle.h5")
        for name in ("reflectance", "sun_zenith_angle", "satellite_zenith_angle", "azimuth_difference", "wavelengths"):
            assert lut[name].dtype == dtype

    def test_angles_can_be_rounded(self, tmp_path):
        """Test rounding away the noise of angles computed from single precision secants."""
        _write_synthetic_twilight_secant_lut(tmp_path / "secant.h5", dtype=np.float32)
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5", angle_decimals=3)
        lut = _read_lut(tmp_path / "angle.h5")
        np.testing.assert_array_equal(lut["sun_zenith_angle"], SYNTH_SUN_ANGLES.astype(np.float32))
        np.testing.assert_array_equal(lut["satellite_zenith_angle"], SYNTH_SAT_ANGLES.astype(np.float32))

    def test_angles_are_sorted(self, tmp_path):
        """Test that the sun zenith angles are stored in increasing order together with their rows."""
        order = [6, 0, 1, 2, 3, 4, 5]
        path_refl = _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_SAT_ANGLES)
        sun_secants = _secants(SYNTH_SUN_ANGLES)
        reflectance = path_refl * sun_secants[None, :, None, None]
        _write_secant_lut(tmp_path / "secant.h5", sun_secants[order], _secants(SYNTH_SAT_ANGLES),
                          reflectance[:, order])
        rayleigh.convert_lut_to_angle_format(tmp_path / "secant.h5", tmp_path / "angle.h5")
        lut = _read_lut(tmp_path / "angle.h5")
        np.testing.assert_allclose(lut["sun_zenith_angle"], SYNTH_SUN_ANGLES, rtol=0, atol=1e-10)
        np.testing.assert_allclose(lut["reflectance"][:, [0, 3, 6]], path_refl[:, [0, 3, 6]], rtol=1e-12, atol=1e-15)


class TestMultilinearInterpolation:
    """Test the multilinear interpolation on axes with uneven steps."""

    axes = (np.array([0., 10., 40.]), np.array([0., 90., 180.]), np.array([0., 60.]))
    values = np.arange(18.).reshape((3, 3, 2)) ** 2

    def _interpolate(self, *points, dtype=np.float64):
        axes = tuple(axis.astype(dtype) for axis in self.axes)
        points = tuple(np.array(point, dtype=dtype) for point in points)
        return rayleigh._multilinear_interpolation(axes, self.values.astype(dtype), points)

    def test_exact_at_nodes(self):
        """Test that the values at the grid nodes are returned unchanged."""
        res = self._interpolate([0., 10., 40., 10.], [0., 90., 180., 180.], [0., 60., 60., 0.])
        np.testing.assert_array_equal(res, [0., 81., 289., 100.])

    def test_linear_between_nodes_along_one_axis(self):
        """Test that the interpolation is linear in the coordinate, not in the index."""
        res = self._interpolate([20., 25., 10.], [0., 0., 30.], [0., 0., 60.])
        # nodes used: (10, 0, 0) = 36, (40, 0, 0) = 144, (10, 0, 60) = 49, (10, 90, 60) = 81
        np.testing.assert_allclose(res, [36. + (144. - 36.) / 3., 36. + (144. - 36.) / 2., 49. + (81. - 49.) / 3.],
                                   rtol=1e-14)

    def test_cell_centre_is_mean_of_corners(self):
        """Test the interpolation in all three dimensions at once."""
        res = self._interpolate([25.], [135.], [30.])
        np.testing.assert_allclose(res, [self.values[1:, 1:, :].mean()], rtol=1e-14)

    def test_points_outside_are_clipped_to_axis_range(self):
        """Test that points outside of the grid get the value at the edge of the grid."""
        res = self._interpolate([-5., 50., 10.], [0., 200., -10.], [0., 60., 75.])
        np.testing.assert_array_equal(res, [0., 289., 49.])

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_dtype_and_shape_are_preserved(self, dtype):
        """Test that the result has the dtype and the shape of the input."""
        res = self._interpolate([[20., 25.], [10., 0.]], [[0., 0.], [30., 0.]], [[0., 0.], [60., 0.]], dtype=dtype)
        assert res.dtype == dtype
        assert res.shape == (2, 2)
        np.testing.assert_allclose(res, [[72., 90.], [49. + 32. / 3., 0.]], rtol=1e-6)


SYNTH_WIDE_SAT_ANGLES = np.array([0., 60., 80., 89.])
#: Index of the 500 nm wavelength in the synthetic LUTs, 0.5 in the micrometers that the Rayleigh class takes
WVL_500 = 1


def _write_angle_lut(path, sun_angles, sat_angles, path_reflectance, dtype=np.float64):
    """Write a LUT in the angle format: zenith angle axes and an un-normalised path reflectance."""
    import h5py

    with h5py.File(path, "w") as h5f:
        h5f.attrs["format_version"] = "2.0"
        h5f.attrs["path_normalization"] = "none"
        h5f["wavelengths"] = SYNTH_WAVELENGTHS.astype(dtype)
        h5f["sun_zenith_angle"] = np.asarray(sun_angles, dtype=dtype)
        h5f["azimuth_difference"] = SYNTH_AZIMUTHS.astype(dtype)
        h5f["satellite_zenith_angle"] = np.asarray(sat_angles, dtype=dtype)
        h5f["reflectance"] = np.asarray(path_reflectance, dtype=dtype)


@pytest.fixture
def angle_lut_dir(tmp_path):
    """Create a synthetic angle-axis LUT reaching to 95 degrees sun zenith angle and 89 degrees view angle."""
    _write_angle_lut(_lut_path(tmp_path), SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES,
                     _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES))
    return tmp_path


@pytest.fixture
def angle_lut_rayleigh(angle_lut_dir):
    """Get a Rayleigh object using the synthetic angle-axis LUT."""
    with _rayleigh_with_lut_dir(angle_lut_dir) as rayl:
        yield rayl


def _expected_path_percent(sun_angle, azimuth, sat_angle):
    """Get the path reflectance in percent that the synthetic LUT was made from, for 500 nm."""
    azimuth_index = list(SYNTH_AZIMUTHS).index(azimuth)
    return 100 * _synthetic_path_reflectance([sun_angle], [sat_angle])[WVL_500, 0, azimuth_index, 0]


class TestPathReflectanceFromAngleLUT:
    """Test getting the un-normalised path reflectance from an angle-axis LUT."""

    def test_exact_at_nodes(self, angle_lut_rayleigh):
        """Test that the LUT values are returned in percent at the grid nodes."""
        res = angle_lut_rayleigh.get_path_reflectance(
            np.array([0., 60., 89., 91.]), np.array([0., 60., 80., 89.]), np.array([180., 180., 180., 180.]), 0.5)
        expected = [_expected_path_percent(0., 0., 0.), _expected_path_percent(60., 0., 60.),
                    _expected_path_percent(89., 0., 80.), _expected_path_percent(91., 0., 89.)]
        np.testing.assert_allclose(res, expected, rtol=1e-12)

    def test_azimuth_convention(self, angle_lut_rayleigh):
        """Test that the LUT's azimuth coordinate is 180 degrees minus the azimuth difference, as in get_reflectance."""
        res = angle_lut_rayleigh.get_path_reflectance(
            np.array([60., 60., 60.]), np.array([60., 60., 60.]), np.array([0., 60., 120.]), 0.5)
        expected = [_expected_path_percent(60., 180., 60.), _expected_path_percent(60., 120., 60.),
                    _expected_path_percent(60., 60., 60.)]
        np.testing.assert_allclose(res, expected, rtol=1e-12)
        assert res[0] > res[1] > res[2]

    def test_linear_in_angle_between_nodes(self, angle_lut_rayleigh):
        """Test the interpolation between nodes that are not evenly spaced."""
        res = angle_lut_rayleigh.get_path_reflectance(
            np.array([86., 30.]), np.array([0., 70.]), np.array([180., 180.]), 0.5)
        expected = [0.75 * _expected_path_percent(85., 0., 0.) + 0.25 * _expected_path_percent(89., 0., 0.),
                    0.25 * (_expected_path_percent(0., 0., 60.) + _expected_path_percent(60., 0., 60.) +
                            _expected_path_percent(0., 0., 80.) + _expected_path_percent(60., 0., 80.))]
        np.testing.assert_allclose(res, expected, rtol=1e-12)

    def test_continuous_through_the_terminator(self, angle_lut_rayleigh):
        """Test that the path is finite, positive and continuous through 90 degrees, and zero past the LUT's end."""
        sun_zenith = np.linspace(85., 100., 301)
        res = angle_lut_rayleigh.get_path_reflectance(sun_zenith, np.full(301, 30.), np.full(301, 90.), 0.5)
        assert np.isfinite(res).all()
        assert (res >= 0).all()
        assert (res[sun_zenith < 95.] > 0).all()
        steps = np.diff(res)
        assert (steps <= 0).all()
        assert np.abs(steps).max() < 0.02 * res[0]
        np.testing.assert_array_equal(res[sun_zenith >= 95.], 0)

    def test_large_view_angles_are_used(self, angle_lut_rayleigh):
        """Test that the view angle is used up to the end of the LUT's axis and clipped there."""
        res = angle_lut_rayleigh.get_path_reflectance(
            np.array([60., 60., 60., 60.]), np.array([70.5, 80., 89., 89.9]), np.array([180., 180., 180., 180.]), 0.5)
        assert res[0] < res[1] < res[2]
        np.testing.assert_allclose(res[1:], [_expected_path_percent(60., 0., 80.), _expected_path_percent(60., 0., 89.),
                                             _expected_path_percent(60., 0., 89.)], rtol=1e-12)

    def test_nan_angles_are_handled_like_zero(self, angle_lut_rayleigh):
        """Test that invalid angles are treated like get_reflectance treats them."""
        res = angle_lut_rayleigh.get_path_reflectance(
            np.array([np.nan, 60.]), np.array([60., np.nan]), np.array([180., 180.]), 0.5)
        np.testing.assert_allclose(res, [_expected_path_percent(0., 0., 60.), _expected_path_percent(60., 0., 0.)],
                                   rtol=1e-12)

    @pytest.mark.parametrize("lut_dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("use_dask", [False, True])
    def test_dtype_and_laziness_are_preserved(self, tmp_path, lut_dtype, dtype, use_dask):
        """Test that the result has the dtype of the angles and that dask arrays stay lazy with their chunks."""
        _write_angle_lut(_lut_path(tmp_path), SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES,
                         _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES), dtype=lut_dtype)
        angles = [np.array([[86., 91., 30.], [60., 97., 0.]], dtype=dtype),
                  np.array([[0., 89., 65.], [85., 10., 0.]], dtype=dtype),
                  np.array([[180., 180., 30.], [70., 0., 180.]], dtype=dtype)]
        with _rayleigh_with_lut_dir(tmp_path) as rayl:
            expected = rayl.get_path_reflectance(*[arr.astype(np.float64) for arr in angles], 0.5)
            if use_dask:
                angles = [da.from_array(arr, chunks=(1, 2)) for arr in angles]
            with unittest.mock.patch.object(rayl, "_interp_path_reflectance_by_angles",
                                            wraps=rayl._interp_path_reflectance_by_angles) as interp:
                res = rayl.get_path_reflectance(*angles, 0.5)
                assert interp.called is not use_dask

        if use_dask:
            assert isinstance(res, da.Array)
            assert res.chunks == ((1, 1), (2, 1))
            assert res.dtype == dtype
            res = res.compute()
        assert isinstance(res, np.ndarray)
        assert res.dtype == dtype
        np.testing.assert_allclose(res, expected, rtol=2e-6, atol=1e-6)

    def test_wavelength_outside_range_gives_zero(self, angle_lut_rayleigh):
        """Test that there is no path reflectance for wavelengths that the LUT does not cover."""
        res = angle_lut_rayleigh.get_path_reflectance(np.array([60.]), np.array([60.]), np.array([180.]), 1.2)
        np.testing.assert_array_equal(res, [0.])

    @pytest.mark.parametrize("use_dask", [False, True])
    def test_airmass_normalises_the_path(self, angle_lut_rayleigh, use_dask):
        """Test that the path is multiplied by the air mass that the caller supplies."""
        angles = [np.array([60., 89., 91.]), np.array([0., 60., 80.]), np.array([180., 180., 180.])]
        airmass = np.array([2., 26.96, 37.92])
        plain = angle_lut_rayleigh.get_path_reflectance(*angles, 0.5)
        if use_dask:
            angles = [da.from_array(arr, chunks=2) for arr in angles]
            airmass = da.from_array(airmass, chunks=2)
        res = angle_lut_rayleigh.get_path_reflectance(*angles, 0.5, airmass=airmass)
        assert isinstance(res, da.Array if use_dask else np.ndarray)
        np.testing.assert_allclose(res, plain * np.array([2., 26.96, 37.92]), rtol=1e-12)

    def test_result_is_clipped_to_valid_reflectances(self, angle_lut_rayleigh):
        """Test that a large air mass can't make the reflectance exceed 100 percent."""
        res = angle_lut_rayleigh.get_path_reflectance(np.array([60.]), np.array([0.]), np.array([180.]), 0.5,
                                                      airmass=np.array([1000.]))
        np.testing.assert_array_equal(res, [100.])

    def test_redband_relaxes_the_path(self, angle_lut_rayleigh):
        """Test that the path is reduced over bright scenes like in get_reflectance."""
        angles = [np.array([60., 60., 60.]), np.array([0., 0., 0.]), np.array([180., 180., 180.])]
        plain = angle_lut_rayleigh.get_path_reflectance(*angles, 0.5)
        res = angle_lut_rayleigh.get_path_reflectance(*angles, 0.5, redband=np.array([10., 60., 100.]))
        np.testing.assert_allclose(res, plain * [1., 0.5, 0.], rtol=1e-12)


@pytest.fixture
def secant_lut_rayleigh(tmp_path):
    """Get a Rayleigh object using a synthetic LUT in the original format, reaching to 87.7 and 70.5 degrees."""
    sun_secants = np.linspace(1., 24.75, 20)
    sat_secants = np.linspace(1., 3., 5)
    _write_secant_lut(_lut_path(tmp_path), sun_secants, sat_secants,
                      _synthetic_normalised_reflectance(sun_secants, sat_secants))
    with _rayleigh_with_lut_dir(tmp_path) as rayl:
        yield rayl


class TestPathReflectanceFromSecantLUT:
    """Test getting the un-normalised path reflectance from a LUT in the original format."""

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("use_dask", [False, True])
    def test_is_reflectance_times_cosine(self, secant_lut_rayleigh, dtype, use_dask):
        """Test that the normalisation of the LUT is taken out again."""
        sun_zenith = np.array([0., 30., 60., 75., 87.], dtype=dtype)
        sat_zenith = np.array([0., 20., 40., 60., 70.], dtype=dtype)
        azidiff = np.array([0., 45., 90., 135., 180.], dtype=dtype)
        normalised = secant_lut_rayleigh.get_reflectance(sun_zenith, sat_zenith, azidiff, 0.5)
        args = [sun_zenith, sat_zenith, azidiff]
        if use_dask:
            args = [da.from_array(arr, chunks=2) for arr in args]

        res = secant_lut_rayleigh.get_path_reflectance(*args, 0.5)

        if use_dask:
            assert isinstance(res, da.Array)
            assert res.chunks == ((2, 2, 1),)
            res = res.compute()
        assert res.dtype == dtype
        np.testing.assert_allclose(res, normalised * np.cos(np.deg2rad(sun_zenith)), rtol=1e-6)
        assert (res > 0).all()

    def test_frozen_beyond_the_axes(self, secant_lut_rayleigh):
        """Test that the path stays at the value of the last sun and view angles of the LUT."""
        max_sun_zenith = np.rad2deg(np.arccos(1 / 24.75))
        max_sat_zenith = np.rad2deg(np.arccos(1 / 3.))
        at_the_edge = secant_lut_rayleigh.get_path_reflectance(
            np.array([max_sun_zenith]), np.array([max_sat_zenith]), np.array([90.]), 0.5)
        res = secant_lut_rayleigh.get_path_reflectance(
            np.array([88., 90., 95., np.nan]), np.array([75., 89., 89., 89.]), np.array([90., 90., 90., 90.]), 0.5)
        np.testing.assert_allclose(res[:3], np.repeat(at_the_edge, 3), rtol=1e-12)
        assert np.isfinite(res).all()


class TestReflectanceFromAngleLUT:
    """Test that get_reflectance keeps returning a 1 / cos(sun zenith angle) normalised path with an angle-axis LUT."""

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("use_dask", [False, True])
    def test_is_path_reflectance_over_cosine(self, angle_lut_rayleigh, dtype, use_dask):
        """Test the plane-parallel normalisation below the maximum sun zenith angle."""
        sun_zenith = np.array([0., 30., 60., 86., 87.9], dtype=dtype)
        sat_zenith = np.array([0., 20., 70., 85., 89.], dtype=dtype)
        azidiff = np.array([0., 45., 90., 135., 180.], dtype=dtype)
        path = angle_lut_rayleigh.get_path_reflectance(sun_zenith, sat_zenith, azidiff, 0.5)
        args = [sun_zenith, sat_zenith, azidiff]
        if use_dask:
            args = [da.from_array(arr, chunks=2) for arr in args]

        res = angle_lut_rayleigh.get_reflectance(*args, 0.5)

        if use_dask:
            assert isinstance(res, da.Array)
            assert res.chunks == ((2, 2, 1),)
            res = res.compute()
        assert res.dtype == dtype
        np.testing.assert_allclose(res, path / np.cos(np.deg2rad(sun_zenith)), rtol=1e-5)
        assert res[4] > 100 * 0.05 * (95. - 87.9) / 95. / np.cos(np.deg2rad(87.9))  # the view angle of 89 is used

    def test_frozen_above_88_degrees_by_default(self, angle_lut_rayleigh):
        """Test that the normalised path stays at its value at 88 degrees, where 1 / cos stops making sense."""
        at_88 = angle_lut_rayleigh.get_reflectance(np.array([88.]), np.array([30.]), np.array([90.]), 0.5)
        res = angle_lut_rayleigh.get_reflectance(
            np.array([87., 88.5, 90., 91., 99.]), np.full(5, 30.), np.full(5, 90.), 0.5)
        assert res[0] < at_88[0]
        np.testing.assert_allclose(res[1:], np.repeat(at_88, 4), rtol=1e-12)

    def test_maximum_sun_zenith_angle_is_configurable(self, angle_lut_dir):
        """Test choosing where the normalised path is frozen."""
        with _rayleigh_with_lut_dir(angle_lut_dir, max_sun_zenith=80.) as rayl:
            assert rayl.max_sun_zenith == 80.
            res = rayl.get_reflectance(np.array([70., 80., 85., 91.]), np.full(4, 30.), np.full(4, 90.), 0.5)
            path = rayl.get_path_reflectance(np.array([70., 80.]), np.full(2, 30.), np.full(2, 90.), 0.5)
        np.testing.assert_allclose(res, path[[0, 1, 1, 1]] / np.cos(np.deg2rad([70., 80., 80., 80.])), rtol=1e-12)

    @pytest.mark.parametrize("max_sun_zenith", [90., 95., 0., -1.])
    def test_maximum_sun_zenith_angle_must_be_below_90(self, angle_lut_dir, max_sun_zenith):
        """Test that a maximum where 1 / cos is singular or negative is refused."""
        with pytest.raises(ValueError, match="max_sun_zenith"):
            with _rayleigh_with_lut_dir(angle_lut_dir, max_sun_zenith=max_sun_zenith):
                pass

    def test_default_maximum_sun_zenith_angle(self, angle_lut_rayleigh):
        """Test the default sun zenith angle above which the normalised path is frozen."""
        assert angle_lut_rayleigh.max_sun_zenith == 88.

    def test_nan_angles_are_handled_like_zero(self, angle_lut_rayleigh):
        """Test that invalid angles are treated like with a LUT in the original format."""
        res = angle_lut_rayleigh.get_reflectance(np.array([np.nan]), np.array([np.nan]), np.array([180.]), 0.5)
        np.testing.assert_allclose(res, [_expected_path_percent(0., 0., 0.)], rtol=1e-12)


class TestRoundTrip:
    """Test that converting a LUT to the angle format does not change what it gives."""

    @pytest.mark.parametrize("use_dask", [False, True])
    def test_converted_lut_gives_the_same_reflectance_at_the_nodes(self, tmp_path, use_dask):
        """Test get_reflectance on the nodes of the original LUT, edges included."""
        sun_secants = np.linspace(1., 24.75, 20)
        sat_secants = np.linspace(1., 3., 5)
        old_dir, new_dir = tmp_path / "old", tmp_path / "new"
        _write_secant_lut(_lut_path(old_dir), sun_secants, sat_secants,
                          _synthetic_normalised_reflectance(sun_secants, sat_secants))
        rayleigh.convert_lut_to_angle_format(_lut_path(old_dir), _lut_path(new_dir))
        sun_zenith, sat_zenith, azidiff = np.meshgrid(np.rad2deg(np.arccos(1 / sun_secants)),
                                                      np.rad2deg(np.arccos(1 / sat_secants)),
                                                      np.array([0., 17., 60., 111., 180.]), indexing="ij")
        args = [sun_zenith, sat_zenith, azidiff]
        if use_dask:
            args = [da.from_array(arr, chunks=(7, 5, 5)) for arr in args]

        with _rayleigh_with_lut_dir(old_dir) as rayl:
            expected = np.asarray(rayl.get_reflectance(*args, 0.45))
            expected_path = np.asarray(rayl.get_path_reflectance(*args, 0.45))
        with _rayleigh_with_lut_dir(new_dir) as rayl:
            res = np.asarray(rayl.get_reflectance(*args, 0.45))
            res_path = np.asarray(rayl.get_path_reflectance(*args, 0.45))

        assert expected.min() > 1.
        np.testing.assert_allclose(res, expected, rtol=1e-9)
        np.testing.assert_allclose(res_path, expected_path, rtol=1e-9)


class TestLocalLUTFile:
    """Test pointing the Rayleigh class at a LUT file instead of the downloaded ones."""

    @staticmethod
    def _write_lut(path):
        _write_angle_lut(path, SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES,
                         _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES))

    @staticmethod
    @contextlib.contextmanager
    def _config(tmp_path, **options):
        from pyspectral.testing import override_config

        config = {"rsr_dir": str(tmp_path), "rayleigh_dir": str(tmp_path), "download_from_internet": True}
        with override_config({**config, **options}), \
                unittest.mock.patch("pyspectral.rayleigh.download_luts") as download:
            yield download

    @pytest.mark.parametrize("as_type", [str, Path])
    def test_lut_filename_argument(self, tmp_path, as_type):
        """Test giving the LUT file to the constructor: it is used, and nothing is downloaded."""
        lut_path = tmp_path / "somewhere" / "my_lut.h5"
        lut_path.parent.mkdir()
        self._write_lut(lut_path)
        with self._config(tmp_path) as download:
            rayl = rayleigh.Rayleigh("UFO", "ufo", lut_filename=as_type(lut_path))
            res = rayl.get_path_reflectance(np.array([91.]), np.array([89.]), np.array([180.]), 0.5)
        download.assert_not_called()
        assert rayl.reflectance_lut_filename == lut_path
        np.testing.assert_allclose(res, [_expected_path_percent(91., 0., 89.)], rtol=1e-12)

    @pytest.mark.parametrize("atmosphere_key", ["midlatitude summer", "midlatitude_summer"])
    def test_lut_file_from_config(self, tmp_path, atmosphere_key):
        """Test configuring the LUT file of one aerosol type and atmosphere."""
        lut_path = tmp_path / "my_lut.h5"
        self._write_lut(lut_path)
        lut_files = {"rayleigh_only": {atmosphere_key: str(lut_path)}}
        with self._config(tmp_path, rayleigh_lut_files=lut_files) as download:
            rayl = rayleigh.Rayleigh("UFO", "ufo", atmosphere="midlatitude summer", aerosol_type="rayleigh_only")
        download.assert_not_called()
        assert rayl.reflectance_lut_filename == lut_path

    @pytest.mark.parametrize(
        ("atmosphere", "aerosol_type"),
        [("us-standard", "rayleigh_only"), ("midlatitude summer", "desert_aerosol")],
    )
    def test_configured_lut_file_is_only_for_its_aerosol_type_and_atmosphere(self, tmp_path, atmosphere, aerosol_type):
        """Test that the other LUTs are still the downloaded ones."""
        lut_files = {"rayleigh_only": {"midlatitude summer": str(tmp_path / "my_lut.h5")}}
        with self._config(tmp_path, rayleigh_lut_files=lut_files) as download:
            rayl = rayleigh.Rayleigh("UFO", "ufo", atmosphere=atmosphere, aerosol_type=aerosol_type)
        download.assert_called_once_with(aerosol_types=[aerosol_type])
        expected = tmp_path / aerosol_type / f"rayleigh_lut_{atmosphere.replace(' ', '_')}.h5"
        assert rayl.reflectance_lut_filename == expected

    def test_lut_filename_argument_wins_over_config(self, tmp_path):
        """Test that the constructor argument has priority."""
        lut_files = {"rayleigh_only": {"us-standard": str(tmp_path / "configured.h5")}}
        with self._config(tmp_path, rayleigh_lut_files=lut_files):
            rayl = rayleigh.Rayleigh("UFO", "ufo", atmosphere="us-standard", aerosol_type="rayleigh_only",
                                     lut_filename=tmp_path / "argument.h5")
        assert rayl.reflectance_lut_filename == tmp_path / "argument.h5"


class TestSelectedLUTVersion:
    """Test the version check of the LUTs when the angle-axis LUT is selected for the rayleigh_only aerosol type."""

    @staticmethod
    @contextlib.contextmanager
    def _luts_on_disk(tmp_path, rayleigh_only_version, **config_options):
        """Fake up-to-date default LUTs on disk, with the given version of the rayleigh_only LUT."""
        from pyspectral.testing import mock_rayleigh_luts, override_config
        from pyspectral.utils import ATM_CORRECTION_LUT_VERSION

        config = {"rsr_dir": str(tmp_path), "rayleigh_dir": str(tmp_path), "download_from_internet": True}
        with override_config({**config, **config_options}), mock_rayleigh_luts(rayleigh_dir=tmp_path), \
                unittest.mock.patch("pyspectral.rayleigh.download_luts") as download:
            version_filename = ATM_CORRECTION_LUT_VERSION["rayleigh_only"]["filename"]
            (tmp_path / "rayleigh_only" / version_filename).write_text(rayleigh_only_version)
            yield download

    def test_check_and_download_only_fetches_the_selected_version(self, tmp_path):
        """Test that selecting v2.0.0 makes the v1.0.1 rayleigh_only LUT outdated, and no other."""
        with self._luts_on_disk(tmp_path, "v1.0.1", rayleigh_lut_versions={"rayleigh_only": "v2.0.0"}) as download:
            rayleigh.check_and_download()
        download.assert_called_once_with(aerosol_types=["rayleigh_only"], dry_run=False)

    def test_check_and_download_accepts_the_selected_version(self, tmp_path):
        """Test that nothing is downloaded when the selected version is there."""
        with self._luts_on_disk(tmp_path, "v2.0.0", rayleigh_lut_versions={"rayleigh_only": "v2.0.0"}) as download:
            rayleigh.check_and_download()
        download.assert_not_called()

    def test_check_and_download_replaces_a_version_that_is_not_selected(self, tmp_path):
        """Test that the default version is fetched again when the angle-axis LUT is there but not selected."""
        with self._luts_on_disk(tmp_path, "v2.0.0") as download:
            rayleigh.check_and_download()
        download.assert_called_once_with(aerosol_types=["rayleigh_only"], dry_run=False)

    @pytest.mark.parametrize(("aerosol_type", "exp_download"), [("rayleigh_only", True), ("desert_aerosol", False)])
    def test_rayleigh_downloads_the_selected_version(self, tmp_path, aerosol_type, exp_download):
        """Test that creating a Rayleigh object fetches the selected version, for its aerosol type only."""
        with self._luts_on_disk(tmp_path, "v1.0.1", rayleigh_lut_versions={"rayleigh_only": "v2.0.0"}) as download:
            rayleigh.Rayleigh("UFO", "ufo", aerosol_type=aerosol_type)
        if exp_download:
            download.assert_called_once_with(aerosol_types=[aerosol_type])
        else:
            download.assert_not_called()


#: Arguments switching every term of the full correction off, leaving the subtraction of the path
ONLY_PATH = {"transmittance": False, "ozone_correction": False, "elevation": False, "spherical_albedo": False}

CORR_SUN_ZENITH = np.array([[0., 30., 60.], [70., 80., 86.]])
CORR_SAT_ZENITH = np.array([[0., 20., 40.], [60., 65., 70.]])
CORR_AZIDIFF = np.array([[0., 45., 90.], [135., 180., 20.]])
CORR_REFL = np.array([[8., 12., 30.], [45., 70., 110.]])
CORR_RED = np.array([[5., 20., 40.], [60., 100., 120.]])


@pytest.fixture(params=["secant", "angle"])
def any_lut_rayleigh(request, tmp_path):
    """Get a Rayleigh object using a synthetic LUT, once in the original format and once in the angle format."""
    if request.param == "secant":
        sun_secants = np.linspace(1., 24.75, 20)
        sat_secants = np.linspace(1., 3., 5)
        _write_secant_lut(_lut_path(tmp_path), sun_secants, sat_secants,
                          _synthetic_normalised_reflectance(sun_secants, sat_secants))
    else:
        _write_angle_lut(_lut_path(tmp_path), SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES,
                         _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES))
    with _rayleigh_with_lut_dir(tmp_path) as rayl:
        yield rayl


def _corr_args(dtype=np.float64, use_dask=False):
    args = [arr.astype(dtype) for arr in (CORR_REFL, CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF)]
    if use_dask:
        args = [da.from_array(arr, chunks=(1, 2)) for arr in args]
    return args


class TestCorrectedReflectanceOnlyPath:
    """Test that the full correction with every term switched off is the subtraction of the path, as before."""

    @pytest.mark.parametrize("use_dask", [False, True])
    def test_plane_parallel_airmass_gives_reflectance_minus_get_reflectance(self, any_lut_rayleigh, use_dask):
        """Test that it is identical to what is done today: the reflectance minus ``get_reflectance``."""
        args = _corr_args(use_dask=use_dask)
        expected = CORR_REFL - any_lut_rayleigh.get_reflectance(CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF, 0.5)
        res = any_lut_rayleigh.get_corrected_reflectance(*args, 0.5, airmass="plane", **ONLY_PATH)
        np.testing.assert_array_equal(np.asarray(res), expected)

    def test_plane_parallel_airmass_with_redband_is_the_relaxed_subtraction(self, any_lut_rayleigh):
        """Test that the bright blend is the relaxation of the correction that ``get_reflectance`` does."""
        path = any_lut_rayleigh.get_reflectance(CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF, 0.5, redband=CORR_RED)
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, airmass="plane", redband=CORR_RED,
                                                         **ONLY_PATH)
        np.testing.assert_allclose(res, CORR_REFL - path, rtol=1e-13)
        # nothing is corrected where the red band is at 100 % or more
        np.testing.assert_array_equal(res[1, 1:], CORR_REFL[1, 1:])

    def test_default_airmass_is_li_and_shibata(self, any_lut_rayleigh):
        """Test that the un-normalised path is multiplied with the air mass of Li and Shibata by default."""
        airmass = atm.li_shibata_airmass(np.cos(np.deg2rad(CORR_SUN_ZENITH)))
        path = any_lut_rayleigh.get_path_reflectance(CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF, 0.5)
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **ONLY_PATH)
        np.testing.assert_allclose(res, CORR_REFL - path * airmass, rtol=1e-13)
        explicit = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, airmass="li_shibata", **ONLY_PATH)
        np.testing.assert_array_equal(res, explicit)

    def test_sun_airmass_of_the_caller_is_used(self, any_lut_rayleigh):
        """Test that the path is normalised with the air mass that the observations were normalised with."""
        airmass = np.full(CORR_REFL.shape, 3.)
        path = any_lut_rayleigh.get_path_reflectance(CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF, 0.5)
        for airmass_name in ("li_shibata", "plane"):
            res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, sun_airmass=airmass,
                                                             airmass=airmass_name, **ONLY_PATH)
            np.testing.assert_allclose(res, CORR_REFL - path * 3., rtol=1e-13)

    def test_unknown_airmass_is_refused(self, any_lut_rayleigh):
        """Test the error for an air mass that does not exist."""
        with pytest.raises(ValueError, match="kasten"):
            any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, airmass="kasten", **ONLY_PATH)

    def test_wavelength_outside_of_the_lut_is_not_changed(self, any_lut_rayleigh):
        """Test that nothing is subtracted for a band that the LUT does not cover."""
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 1.2, **ONLY_PATH)
        np.testing.assert_array_equal(res, CORR_REFL)

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    @pytest.mark.parametrize("airmass", ["li_shibata", "plane"])
    def test_dask_is_lazy_and_like_numpy(self, any_lut_rayleigh, dtype, airmass):
        """Test that dask input stays lazy with its chunks, and gives the same as numpy input in the same dtype."""
        kwargs = dict(airmass=airmass, redband=CORR_RED.astype(dtype), **ONLY_PATH)
        expected = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype), 0.5, **kwargs)
        assert isinstance(expected, np.ndarray)
        assert expected.dtype == dtype

        kwargs["redband"] = da.from_array(kwargs["redband"], chunks=(1, 2))
        with unittest.mock.patch.object(any_lut_rayleigh, "_interp_path_reflectance_by_angles",
                                        wraps=any_lut_rayleigh._interp_path_reflectance_by_angles) as interp:
            res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype, use_dask=True), 0.5, **kwargs)
            interp.assert_not_called()

        assert isinstance(res, da.Array)
        assert res.chunks == ((1, 1), (2, 1))
        assert res.dtype == dtype
        np.testing.assert_array_equal(res.compute(), expected)

    def test_numpy_and_dask_inputs_can_be_mixed(self, any_lut_rayleigh):
        """Test that a lazy reflectance can be corrected with angles in memory."""
        refl, *angles = _corr_args()
        expected = any_lut_rayleigh.get_corrected_reflectance(refl, *angles, 0.5, **ONLY_PATH)
        res = any_lut_rayleigh.get_corrected_reflectance(da.from_array(refl, chunks=(1, 2)), *angles, 0.5, **ONLY_PATH)
        assert isinstance(res, da.Array)
        assert res.chunks == ((1, 1), (2, 1))
        np.testing.assert_array_equal(res.compute(), expected)


def _terms(**switched_on):
    """Get the arguments switching on only the given terms of the full correction."""
    return {**ONLY_PATH, **switched_on}


class TestCorrectedReflectanceElevation:
    """Test the scaling of the correction with the pressure at the height of the surface."""

    HEIGHT = np.array([[0., 950., 4000.], [8000., np.nan, 100.]])

    def _path(self, rayl, **kwargs):
        return rayl.get_corrected_reflectance(*_corr_args(), 0.5, return_path=True, **_terms(elevation=True),
                                              **kwargs)[1]

    def test_path_can_be_returned(self, any_lut_rayleigh):
        """Test that the path that was subtracted is returned on demand: the air mass normalised one."""
        airmass = atm.li_shibata_airmass(np.cos(np.deg2rad(CORR_SUN_ZENITH)))
        expected = any_lut_rayleigh.get_path_reflectance(CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF, 0.5) * airmass
        res, path = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, return_path=True, **ONLY_PATH)
        np.testing.assert_allclose(path, expected, rtol=1e-13)
        np.testing.assert_allclose(res, CORR_REFL - expected, rtol=1e-13)

    def test_path_scales_with_the_pressure_ratio(self, any_lut_rayleigh):
        """Test that path(h) / path(0) is exp(-h / 8000 m), and that an invalid height is taken as sea level."""
        at_sea_level = self._path(any_lut_rayleigh)
        res = self._path(any_lut_rayleigh, surface_height=self.HEIGHT)
        expected = np.exp(-np.nan_to_num(self.HEIGHT) / 8000.)
        np.testing.assert_allclose(res / at_sea_level, expected, rtol=1e-13)
        np.testing.assert_allclose(self._path(any_lut_rayleigh, surface_height=np.zeros((2, 3))), at_sea_level)

    def test_corrected_reflectance_uses_the_scaled_path(self, any_lut_rayleigh):
        """Test that less is subtracted over high ground."""
        kwargs = dict(surface_height=self.HEIGHT, return_path=True, **_terms(elevation=True))
        res, path = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **kwargs)
        np.testing.assert_allclose(res, CORR_REFL - path, rtol=1e-13)
        at_sea_level = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **_terms(elevation=True))
        assert (res[0, 1:] > at_sea_level[0, 1:]).all()

    def test_elevation_can_be_switched_off(self, any_lut_rayleigh):
        """Test that the height is ignored when the term is off."""
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, surface_height=self.HEIGHT, **ONLY_PATH)
        expected = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **ONLY_PATH)
        np.testing.assert_array_equal(res, expected)

    def test_scalar_height(self, any_lut_rayleigh):
        """Test that one height can be given for all pixels."""
        res = self._path(any_lut_rayleigh, surface_height=950.)
        np.testing.assert_allclose(res / self._path(any_lut_rayleigh), np.exp(-950. / 8000.), rtol=1e-13)

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_dask_is_lazy_and_like_numpy(self, any_lut_rayleigh, dtype):
        """Test that both results stay lazy with dask input, also when the heights are in memory."""
        kwargs = dict(surface_height=self.HEIGHT.astype(dtype), return_path=True, **_terms(elevation=True))
        expected = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype), 0.5, **kwargs)
        results = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype, use_dask=True), 0.5, **kwargs)
        for res, exp in zip(results, expected, strict=True):
            assert isinstance(res, da.Array)
            assert res.chunks == ((1, 1), (2, 1))
            assert res.dtype == dtype
            assert exp.dtype == dtype
            np.testing.assert_array_equal(res.compute(), exp)


@contextlib.contextmanager
def _mocked_band(wavelength, response, band_name="green"):
    """Mock the RSR class used by the Rayleigh class to give one band."""
    with patch("pyspectral.rayleigh.RelativeSpectralResponse") as rsr_class:
        rsr_class.return_value.rsr = {band_name: {"det-1": {"wavelength": np.asarray(wavelength),
                                                            "response": np.asarray(response)}}}
        yield rsr_class


BAND_WAVELENGTH = np.linspace(0.46, 0.54, 81)
BAND_RESPONSE = np.exp(-((BAND_WAVELENGTH - 0.5) / 0.015) ** 2)

LI_SHIBATA_SUN = atm.li_shibata_airmass(np.cos(np.deg2rad(CORR_SUN_ZENITH)))
LI_SHIBATA_SAT = atm.li_shibata_airmass(np.cos(np.deg2rad(CORR_SAT_ZENITH)))
TAU_500 = atm.rayleigh_optical_depth(0.5)


def _li_shibata_path(rayl, band=0.5):
    return rayl.get_path_reflectance(CORR_SUN_ZENITH, CORR_SAT_ZENITH, CORR_AZIDIFF, band) * LI_SHIBATA_SUN


class TestBandOpticalProperties:
    """Test the Rayleigh optical depth and ozone absorption coefficient that the correction uses for a band."""

    def test_wavelength_gives_the_spectral_values(self, any_lut_rayleigh):
        """Test that a wavelength is taken as it is."""
        assert any_lut_rayleigh.get_rayleigh_optical_depth(0.5) == atm.rayleigh_optical_depth(0.5)
        assert any_lut_rayleigh.get_ozone_absorption_coefficient(0.5) == atm.ozone_absorption_coefficient(0.5)

    def test_band_values_are_integrated_over_response_and_solar_irradiance(self, any_lut_rayleigh):
        """Test that the values of a band are averages over its response, weighted with the solar spectrum."""
        from pyspectral.solar import SolarIrradianceSpectrum
        solar = SolarIrradianceSpectrum()
        irradiance = np.interp(BAND_WAVELENGTH, solar.wavelength, solar.irradiance)
        with _mocked_band(BAND_WAVELENGTH, BAND_RESPONSE):
            tau = any_lut_rayleigh.get_rayleigh_optical_depth("green")
            ozone = any_lut_rayleigh.get_ozone_absorption_coefficient("green")
        np.testing.assert_allclose(
            tau, atm.band_rayleigh_optical_depth(BAND_WAVELENGTH, BAND_RESPONSE, irradiance), rtol=1e-12)
        np.testing.assert_allclose(
            ozone, atm.band_ozone_absorption_coefficient(BAND_WAVELENGTH, BAND_RESPONSE, irradiance), rtol=1e-12)
        # not the same as without the solar weight, nor as the value at the centre
        assert tau != atm.band_rayleigh_optical_depth(BAND_WAVELENGTH, BAND_RESPONSE)
        np.testing.assert_allclose(tau, atm.rayleigh_optical_depth(0.5), rtol=0.02)
        assert tau > atm.rayleigh_optical_depth(0.5)

    def test_band_values_are_read_once(self, any_lut_rayleigh):
        """Test that the spectral response is not read again for every call."""
        with _mocked_band(BAND_WAVELENGTH, BAND_RESPONSE) as rsr_class:
            first = any_lut_rayleigh.get_rayleigh_optical_depth("green")
            any_lut_rayleigh.get_ozone_absorption_coefficient("green")
            assert any_lut_rayleigh.get_rayleigh_optical_depth("green") == first
            rsr_class.assert_called_once()


class TestCorrectedReflectanceTransmittance:
    """Test the division by the Rayleigh transmittance and the correction for the spherical albedo."""

    def test_transmittance_on_the_way_down_and_up(self, any_lut_rayleigh):
        """Test that the surface signal is divided by the transmittances for the sun and the view air masses."""
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **_terms(transmittance=True))
        expected = ((CORR_REFL - _li_shibata_path(any_lut_rayleigh))
                    / atm.rayleigh_transmittance(TAU_500, 1 / LI_SHIBATA_SUN)
                    / atm.rayleigh_transmittance(TAU_500, 1 / LI_SHIBATA_SAT))
        np.testing.assert_allclose(res, expected, rtol=1e-13)
        assert (res > CORR_REFL - _li_shibata_path(any_lut_rayleigh)).all()

    def test_air_masses_of_the_caller_are_used(self, any_lut_rayleigh):
        """Test that the sun and view air masses can be given."""
        sun_airmass = np.full(CORR_REFL.shape, 3.)
        sat_airmass = np.full(CORR_REFL.shape, 1.5)
        res, path = any_lut_rayleigh.get_corrected_reflectance(
            *_corr_args(), 0.5, sun_airmass=sun_airmass, sat_airmass=sat_airmass, return_path=True,
            **_terms(transmittance=True))
        expected = ((CORR_REFL - path) / atm.rayleigh_transmittance(TAU_500, 1 / 3.)
                    / atm.rayleigh_transmittance(TAU_500, 1 / 1.5))
        np.testing.assert_allclose(res, expected, rtol=1e-13)

    def test_plane_parallel_airmass(self, any_lut_rayleigh):
        """Test that the plane-parallel air mass uses the cosines, up to the largest sun zenith angle."""
        sun_zenith = np.array([[0., 30., 60.], [70., 80., 89.5]])
        refl, _, sat_zenith, azidiff = _corr_args()
        res, path = any_lut_rayleigh.get_corrected_reflectance(
            refl, sun_zenith, sat_zenith, azidiff, 0.5, airmass="plane", return_path=True,
            **_terms(transmittance=True))
        mus = np.cos(np.deg2rad(np.clip(sun_zenith, 0, 88.)))
        expected = ((CORR_REFL - path) / atm.rayleigh_transmittance(TAU_500, mus)
                    / atm.rayleigh_transmittance(TAU_500, np.cos(np.deg2rad(CORR_SAT_ZENITH))))
        np.testing.assert_allclose(res, expected, rtol=1e-12)

    def test_optical_depth_scales_with_the_pressure_ratio(self, any_lut_rayleigh):
        """Test that the optical depth above an elevated surface is tau * exp(-h / 8000 m)."""
        res, path = any_lut_rayleigh.get_corrected_reflectance(
            *_corr_args(), 0.5, surface_height=4000., return_path=True, **_terms(transmittance=True, elevation=True))
        tau = TAU_500 * np.exp(-0.5)
        expected = ((CORR_REFL - path) / atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SUN)
                    / atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SAT))
        np.testing.assert_allclose(res, expected, rtol=1e-13)

    def test_optical_depth_of_a_band(self, any_lut_rayleigh):
        """Test that the band integrated optical depth is used for a band."""
        with _mocked_band(BAND_WAVELENGTH, BAND_RESPONSE):
            tau = any_lut_rayleigh.get_rayleigh_optical_depth("green")
            res, path = any_lut_rayleigh.get_corrected_reflectance(
                *_corr_args(), "green", return_path=True, **_terms(transmittance=True))
        assert (path > 0).all()
        expected = ((CORR_REFL - path) / atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SUN)
                    / atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SAT))
        np.testing.assert_allclose(res, expected, rtol=1e-13)

    def test_spherical_albedo(self, any_lut_rayleigh):
        """Test the correction for the light reflected back to the surface by the atmosphere."""
        surface = (CORR_REFL - _li_shibata_path(any_lut_rayleigh)) / 100
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **_terms(spherical_albedo=True))
        np.testing.assert_allclose(res, 100 * surface / (1 + surface * atm.spherical_albedo(TAU_500)), rtol=1e-13)

    def test_spherical_albedo_follows_the_transmittance(self, any_lut_rayleigh):
        """Test the order of the two terms, and that the spherical albedo also scales with the pressure."""
        res, path = any_lut_rayleigh.get_corrected_reflectance(
            *_corr_args(), 0.5, surface_height=4000., return_path=True,
            **_terms(transmittance=True, spherical_albedo=True, elevation=True))
        tau = TAU_500 * np.exp(-0.5)
        surface = ((CORR_REFL - path) / 100 / atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SUN)
                   / atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SAT))
        np.testing.assert_allclose(res, 100 * surface / (1 + surface * atm.spherical_albedo(tau)), rtol=1e-13)

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_dask_is_lazy_and_like_numpy(self, any_lut_rayleigh, dtype):
        """Test that dask input stays lazy and gives the same as numpy input in the same dtype."""
        kwargs = dict(surface_height=np.full((2, 3), 500., dtype=dtype), sat_airmass=LI_SHIBATA_SAT.astype(dtype),
                      **_terms(transmittance=True, spherical_albedo=True, elevation=True))
        expected = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype), 0.5, **kwargs)
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype, use_dask=True), 0.5, **kwargs)
        assert isinstance(res, da.Array)
        assert res.chunks == ((1, 1), (2, 1))
        assert res.dtype == dtype
        assert expected.dtype == dtype
        np.testing.assert_array_equal(res.compute(), expected)
        reference = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **kwargs)
        np.testing.assert_allclose(expected, reference, rtol=2e-5 if dtype == np.float32 else 1e-13)


K_O3_500 = atm.ozone_absorption_coefficient(0.5)


class TestCorrectedReflectanceOzone:
    """Test the correction for the absorption by ozone."""

    def _correct(self, rayl, **kwargs):
        return rayl.get_corrected_reflectance(*_corr_args(), 0.5, return_path=True, **_terms(ozone_correction=True),
                                              **kwargs)

    def test_path_is_unchanged_for_the_ozone_column_of_the_lut(self, any_lut_rayleigh):
        """Test that the path is as in the LUT when the ozone column of the observations is that of the LUT."""
        _, path = self._correct(any_lut_rayleigh, ozone=0.345, lut_ozone=0.345)
        np.testing.assert_allclose(path, _li_shibata_path(any_lut_rayleigh), rtol=1e-13)
        _, path = self._correct(any_lut_rayleigh, ozone=rayleigh.DEFAULT_LUT_OZONE_COLUMN)
        np.testing.assert_allclose(path, _li_shibata_path(any_lut_rayleigh), rtol=1e-13)

    def test_default_ozone_column_of_the_lut(self):
        """Test the ozone column that is assumed for a LUT that does not tell: 380 Dobson units."""
        assert rayleigh.DEFAULT_LUT_OZONE_COLUMN == 0.380

    def test_signal_is_divided_by_the_ozone_transmittance(self, any_lut_rayleigh):
        """Test that the transmittance is for the way down and up, and the default column 0.3 atm-cm."""
        res, path = self._correct(any_lut_rayleigh, lut_ozone=0.3)
        t_gas = np.exp(-K_O3_500 * 0.3 * (LI_SHIBATA_SUN + LI_SHIBATA_SAT))
        np.testing.assert_allclose(res, (CORR_REFL - path) / t_gas, rtol=1e-13)
        np.testing.assert_allclose(path, _li_shibata_path(any_lut_rayleigh), rtol=1e-13)
        assert (res > CORR_REFL - path).all()

    def test_path_carries_the_ozone_of_the_observations(self, any_lut_rayleigh):
        """Test that the path is brought from the ozone column of the LUT to that of the observations."""
        airmass = LI_SHIBATA_SUN + LI_SHIBATA_SAT
        res, path = self._correct(any_lut_rayleigh, ozone=0.25, lut_ozone=0.4)
        expected_path = _li_shibata_path(any_lut_rayleigh) * np.exp(K_O3_500 * (0.4 - 0.25) * airmass)
        np.testing.assert_allclose(path, expected_path, rtol=1e-13)
        np.testing.assert_allclose(res, (CORR_REFL - expected_path) / np.exp(-K_O3_500 * 0.25 * airmass), rtol=1e-13)
        # less ozone than in the LUT: more path
        assert (path > _li_shibata_path(any_lut_rayleigh)).all()

    def test_ozone_column_can_be_an_array(self, any_lut_rayleigh):
        """Test an ozone column for each pixel."""
        ozone = np.array([[0.25, 0.3, 0.35], [0.4, 0.45, 0.5]])
        res, _ = self._correct(any_lut_rayleigh, ozone=ozone)
        for index in np.ndindex(ozone.shape):
            expected, _ = self._correct(any_lut_rayleigh, ozone=float(ozone[index]))
            np.testing.assert_allclose(res[index], expected[index], rtol=1e-13)

    def test_ozone_column_from_the_lut_file(self, tmp_path):
        """Test that the ozone column of the LUT is read from the ``ozone_column`` attribute, in Dobson units."""
        import h5py

        _write_angle_lut(_lut_path(tmp_path), SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES,
                         _synthetic_path_reflectance(SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES))
        with h5py.File(_lut_path(tmp_path), "a") as h5f:
            h5f.attrs["ozone_column"] = 345.
        with _rayleigh_with_lut_dir(tmp_path) as rayl:
            assert rayl.lut_ozone_column == pytest.approx(0.345)
            _, path = self._correct(rayl, ozone=0.345)
            np.testing.assert_allclose(path, _li_shibata_path(rayl), rtol=1e-13)
            _, path = self._correct(rayl, ozone=0.345, lut_ozone=0.4)
            assert (path > _li_shibata_path(rayl)).all()

    def test_lut_file_without_ozone_column(self, any_lut_rayleigh):
        """Test that the default is used for a LUT without the attribute."""
        assert any_lut_rayleigh.lut_ozone_column == rayleigh.DEFAULT_LUT_OZONE_COLUMN

    def test_ozone_is_ignored_when_switched_off(self, any_lut_rayleigh):
        """Test that the ozone columns have no effect without the ozone correction."""
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, ozone=0.5, lut_ozone=0.1, **ONLY_PATH)
        np.testing.assert_array_equal(res, any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, **ONLY_PATH))

    def test_band_coefficient_is_used(self, any_lut_rayleigh):
        """Test that the band integrated absorption coefficient is used for a band."""
        with _mocked_band(BAND_WAVELENGTH, BAND_RESPONSE):
            k_o3 = any_lut_rayleigh.get_ozone_absorption_coefficient("green")
            res, path = any_lut_rayleigh.get_corrected_reflectance(
                *_corr_args(), "green", lut_ozone=0.3, return_path=True, **_terms(ozone_correction=True))
        assert k_o3 != K_O3_500
        t_gas = np.exp(-k_o3 * 0.3 * (LI_SHIBATA_SUN + LI_SHIBATA_SAT))
        np.testing.assert_allclose(res, (CORR_REFL - path) / t_gas, rtol=1e-13)

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_dask_is_lazy_and_like_numpy(self, any_lut_rayleigh, dtype):
        """Test that dask input stays lazy and gives the same as numpy input in the same dtype."""
        kwargs = dict(ozone=np.array([[0.25, 0.3, 0.35], [0.4, 0.45, 0.5]], dtype=dtype), return_path=True,
                      **_terms(ozone_correction=True))
        expected = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype), 0.5, **kwargs)
        results = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype, use_dask=True), 0.5, **kwargs)
        for res, exp in zip(results, expected, strict=True):
            assert isinstance(res, da.Array)
            assert res.chunks == ((1, 1), (2, 1))
            assert res.dtype == dtype
            assert exp.dtype == dtype
            np.testing.assert_array_equal(res.compute(), exp)


class TestCorrectedReflectanceAllTerms:
    """Test the complete correction."""

    HEIGHT = np.array([[0., 950., 4000.], [8000., np.nan, 100.]])

    def _expected(self, rayl, red=None):
        airmass = LI_SHIBATA_SUN + LI_SHIBATA_SAT
        pressure = np.exp(-np.nan_to_num(self.HEIGHT) / 8000.)
        tau = TAU_500 * pressure
        path = (_li_shibata_path(rayl) * pressure
                * np.exp(K_O3_500 * (rayleigh.DEFAULT_LUT_OZONE_COLUMN - 0.3) * airmass))
        surface = (CORR_REFL - path) / 100 / np.exp(-K_O3_500 * 0.3 * airmass)
        surface = surface / (atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SUN)
                             * atm.rayleigh_transmittance(tau, 1 / LI_SHIBATA_SAT))
        surface = 100 * surface / (1 + surface * atm.spherical_albedo(tau))
        if red is not None:
            weight = np.clip(1 - (red - 20) / 80, 0, 1)
            surface = weight * surface + (1 - weight) * CORR_REFL
        return surface, path

    def test_every_term_is_on_by_default(self, any_lut_rayleigh):
        """Test the whole chain: path, ozone, transmittance and spherical albedo, at the height of the surface."""
        res, path = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, surface_height=self.HEIGHT,
                                                               return_path=True)
        expected, expected_path = self._expected(any_lut_rayleigh)
        np.testing.assert_allclose(path, expected_path, rtol=1e-13)
        np.testing.assert_allclose(res, expected, rtol=1e-12)

    def test_bright_blend(self, any_lut_rayleigh):
        """Test that the correction fades out between 20 and 100 % in the red band."""
        res = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, surface_height=self.HEIGHT,
                                                         redband=CORR_RED)
        np.testing.assert_allclose(res, self._expected(any_lut_rayleigh, CORR_RED)[0], rtol=1e-12)
        full = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(), 0.5, surface_height=self.HEIGHT)
        # red is 5 and 20 %: the full correction, red is 100 and 120 %: no correction
        np.testing.assert_allclose(res[0, :2], full[0, :2], rtol=1e-13)
        np.testing.assert_allclose(res[1, 1:], CORR_REFL[1, 1:], rtol=1e-13)

    @pytest.mark.parametrize("dtype", [np.float32, np.float64])
    def test_dask_is_lazy_and_like_numpy(self, any_lut_rayleigh, dtype):
        """Test that dask input stays lazy and gives the same as numpy input in the same dtype."""
        kwargs = dict(surface_height=self.HEIGHT.astype(dtype), redband=CORR_RED.astype(dtype), return_path=True)
        expected = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype), 0.5, **kwargs)
        with unittest.mock.patch.object(any_lut_rayleigh, "_correct_reflectance",
                                        wraps=any_lut_rayleigh._correct_reflectance) as correct:
            results = any_lut_rayleigh.get_corrected_reflectance(*_corr_args(dtype, use_dask=True), 0.5, **kwargs)
            correct.assert_not_called()
        for res, exp in zip(results, expected, strict=True):
            assert isinstance(res, da.Array)
            assert res.chunks == ((1, 1), (2, 1))
            assert res.dtype == dtype
            assert exp.dtype == dtype
            np.testing.assert_array_equal(res.compute(), exp)


class TestCorrectedReflectanceAgainstCrefl:
    """Test the correction against known values of crefl, the corrected reflectance algorithm of NASA.

    The reference values are from ``satpy.modifiers._crefl_utils`` (satpy
    0.60, coefficients of crefl 1.7.1) for the VIIRS bands M05, M04 and M03,
    at a sun zenith angle of 60 degrees, a satellite zenith angle of 30
    degrees and a relative azimuth of 120 degrees, at sea level and with 0.3
    atm-cm of ozone (``UO3_VIIRS`` set to 0.3)::

        coeffs = _VIIRSCoefficients(band, 1000)()
        sphalb, rhoray, _, _ = _VIIRSAtmosphereVariables(mus, muv, phi, height, *coeffs)()
        corrected = _run_crefl(refl, mus, muv, phi, height, "viirs", *coeffs)

    crefl has its own Rayleigh path reflectance (``rhoray``), which is free
    of ozone absorption. To compare the other terms, the LUT is here made to
    hold that path, and is declared to be for an atmosphere without ozone.
    What then differs is the Rayleigh optical depth (crefl has that of 6S,
    which is 3 % higher than Bodhaine's in the green band), the ozone
    absorption coefficients, and the water vapour absorption that crefl
    corrects in M05 (0.2 %).

    """

    SUN_ZENITH = 60.
    SAT_ZENITH = 30.
    #: band: (central wavelength, TOA reflectance, crefl path reflectance, crefl corrected reflectance), fractions
    CREFL = {
        "M05": (0.672, 0.08, 0.020288418491716705, 0.06744319331020121),
        "M04": (0.555, 0.10, 0.04554133171489483, 0.07244074832216756),
        "M03": (0.488, 0.13, 0.07499599767042246, 0.07200415852837491),
    }

    @pytest.mark.parametrize(("band", "tolerance"), [("M05", 0.02), ("M04", 0.05), ("M03", 0.02)])
    def test_viirs_true_colour_bands(self, tmp_path, band, tolerance):
        """Test that red and blue are within 2 % and green within 5 % of crefl."""
        central_wavelength, refl, crefl_path, crefl_corrected = self.CREFL[band]
        cos_sun_zenith = np.cos(np.deg2rad(self.SUN_ZENITH))
        # the same un-normalised path at every node of the LUT
        lut_path = np.full((3, len(SYNTH_SUN_ANGLES), len(SYNTH_AZIMUTHS), len(SYNTH_WIDE_SAT_ANGLES)),
                           crefl_path * cos_sun_zenith)
        _write_angle_lut(_lut_path(tmp_path), SYNTH_SUN_ANGLES, SYNTH_WIDE_SAT_ANGLES, lut_path)
        # VIIRS M bands in the visible are about 20 nm wide
        wavelength = central_wavelength + np.linspace(-0.015, 0.015, 31)
        response = np.where(np.abs(wavelength - central_wavelength) <= 0.01, 1., 0.)

        with _rayleigh_with_lut_dir(tmp_path) as rayl, _mocked_band(wavelength, response, band):
            with patch("pyspectral.rayleigh._get_wavelength_adjusted_lut_rayleigh_reflectance",
                       return_value=lut_path[0]):
                res, path = rayl.get_corrected_reflectance(
                    np.array([100 * refl]), np.array([self.SUN_ZENITH]), np.array([self.SAT_ZENITH]),
                    np.array([120.]), band, airmass="plane", ozone=0.3, lut_ozone=0., return_path=True)

        t_gas = np.exp(-rayl.get_ozone_absorption_coefficient(band) * 0.3
                       * (1 / cos_sun_zenith + 1 / np.cos(np.deg2rad(self.SAT_ZENITH))))
        np.testing.assert_allclose(path, 100 * crefl_path * t_gas, rtol=1e-6)
        np.testing.assert_allclose(res, 100 * crefl_corrected, rtol=tolerance)
        assert res < 100 * refl
