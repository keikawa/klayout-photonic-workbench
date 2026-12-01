# KLayout Photonic Workbench

Design photonic integrated circuits interactively in KLayout.
The bundled **General Photonics** PDK includes waveguides, couplers, ring resonators, and other building blocks.

- Place components and route waveguides between ports
- Keep waveguides connected as components move
- Measure path lengths and check connectivity
- Extract component lists and netlists

## Installation

1. Download `klayout-photonic-workbench-*.zip` from [Releases](https://github.com/keikawa/klayout-photonic-workbench/releases/latest).
2. Close KLayout and extract the ZIP into the `salt` folder in your KLayout configuration directory.
3. Start KLayout in editor mode (`klayout -e`).

On Windows, the default location is:

```text
%USERPROFILE%/KLayout/salt/klayout-photonic-workbench/grain.xml
```

## Getting started

1. Create a layout with the **GeneralPhotonics** technology.
2. Use **Instance** to place components from **GeneralPhotonics_PCells**.
3. Select **Waveguide** in the toolbar, then click the start and end ports to connect them.

Use **Path Length** to measure a connected path, **Check** to inspect connectivity, and **Extract** to export component lists and netlists.

## Documentation

Detailed guides are available in Japanese:

- [Routing and editing](docs/routing.md)
- [Defining a PDK](docs/process-json.md)
- [Adding PCells](docs/pcell-api.md)

## License

[MPL-2.0](LICENSE)
