# Myth of Grit on Docker and Unraid

This Java 21 image installs the [Myth of Grit server pack](https://www.curseforge.com/minecraft/modpacks/myth-of-grit/files/all) from CurseForge project 1594629. It checks for updates **when the container starts**. It never restarts a running game. Restart during a maintenance window after backing up the server. Players need a matching client pack.

## First start on Unraid

Use a **new, dedicated** appdata folder. Keep any existing ATM10 world separate. The container runs as UID 99 and GID 100 and needs write access to the entire mounted folder. Only run one container per data folder.

Copy `Dockerfile`, `launch.sh`, `mog.py` and `.dockerignore` together to a build directory outside appdata. In the Unraid terminal, from that directory, run the following for a new installation.

```sh
docker build -t mythofgrit:local .
mkdir -p /mnt/user/appdata/mythofgrit
chown 99:100 /mnt/user/appdata/mythofgrit
```

In Docker → Add Container, set the repository to `mythofgrit:local` and add these mappings. Use a different host port if another server already listens on 25565.

| Setting | Value |
|---|---|
| Network | Bridge |
| Path | Host `/mnt/user/appdata/mythofgrit` to container `/data`, read/write |
| Port | Host 25565 to container 25565 TCP |
| Variable `EULA` | `true` only if you accept the [Minecraft EULA](https://aka.ms/MinecraftEULA) |
| Variable `CURSEFORGE_API_KEY` | Your [CurseForge API key](https://console.curseforge.com), entered literally including any dollar signs |
| Variable `MOG_CHANNEL` | `beta` (default, includes stable releases) or `stable` (release files only) |
| Variable `JVM_OPTS` | Example `-Xms4G -Xmx8G`. Leave memory beyond the heap for Java, Unraid and other applications. |
| Extra parameters | `--stop-timeout=120` to give Minecraft time to save |

Alternatively, run from Bash after building and preparing the directory. Enter the key at the prompt to keep it out of shell history.

```bash
read -rsp 'CurseForge API key: ' CURSEFORGE_API_KEY
export CURSEFORGE_API_KEY
docker run -d --name mythofgrit --stop-timeout=120 \
  -v /mnt/user/appdata/mythofgrit:/data -p 25565:25565 \
  -e EULA=true -e CURSEFORGE_API_KEY -e MOG_CHANNEL=beta \
  -e JVM_OPTS='-Xms4G -Xmx8G' mythofgrit:local
unset CURSEFORGE_API_KEY
docker logs -f mythofgrit
```

Wait for Minecraft's `Done` message before joining. The first start needs space for the ZIP, extracted pack and any existing installation. Keep several GB free in addition to world and backup storage. Java receives Docker's stop signal directly.

## Updates and recovery

The launcher checks [CurseForge file metadata](https://docs.curseforge.com/rest-api/) including linked server packs. It compares file IDs, checks the download length and SHA-1 when supplied, and extracts into a temporary folder under `/data`. It reads the pack's NeoForge version and uses the bundled Linux libraries when complete. Missing libraries trigger the NeoForge installer. The [b1.5 server ZIP](https://www.curseforge.com/minecraft/modpacks/myth-of-grit/files/8830760) includes NeoForge 21.1.250 and defaults to `-Xms4G -Xmx12G`.

* Updates replace `mods`, `libraries`, `defaultconfigs`, `kubejs`, `patchouli_books` and the bundled run scripts. Pack config files overwrite matching local files. Other config files remain. Back up custom changes.
* The launcher keeps worlds, player lists, existing `server.properties` and `user_jvm_args.txt`. Pack settings seed the first install. Minecraft and mods can migrate world data when they start.
* Stop the container and back up all of `/data` before upgrading. The launcher stages downloads and attempts rollback on file replacement errors. This cannot undo a power loss or a world migration. Restore a full matching backup to downgrade.
* If CurseForge is unavailable, set `AUTO_UPDATE=false` to reuse a complete installation without checking the API. First installs and repairs still need a key. Switch it back to `true` to resume checks.
* To reinstall the selected pack, stop the server, back up the directory and remove only `/data/.installed_server_version`. This also clears the downgrade check. Do not switch a newer world to an older pack.
* To update launcher code, rebuild the image and recreate the container with the same mount. Pack updates only require a restart.

## Other settings

| Variable | Behavior |
|---|---|
| `JVM_OPTS` | Replaces `user_jvm_args.txt` for the current launch. Leave unset to use that file. |
| `NEOFORGE_VERSION` | Optional exact loader override. Changing it requires a new installation. |
| `MOTD`, `MAX_PLAYERS` | Set the server list message and player limit. |
| `ONLINE_MODE`, `ALLOW_FLIGHT`, `ENABLE_WHITELIST` | Set the corresponding server properties to `true` or `false`. |
| `WHITELIST_USERS`, `OP_USERS` | Comma-separated names to add via PlayerDB. Operators receive level 4. Enable the whitelist separately. |

Property changes persist on disk. Removing a name from a variable does not revoke access. Use Minecraft commands to remove players or operators. The internal port is always 25565.

## Development

Run `python3 -m unittest -v` with Python 3.11 or newer. GitHub Actions tests the launcher and builds the image. To publish `latest` from main, configure repository variable `DOCKERHUB_REPO` (for example `yourname/docker-mythofgrit`) and secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`. The build needs no CurseForge key. The image contains no modpack files.
