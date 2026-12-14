"""A story the Flam's own store sold, small enough to read in a test.

The stories the store sells are somebody else's work and never live in this repository, so
`flam_store` is read against this one instead: the same entry points `main.lua` writes, the
same player modules with the same field names, and pictures and sounds drawn here.

Three chapters, a wheel of two options, an item and a souvenir the story hands the player, a test
the story walks through on its own, and a closing modal.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from daisy2telmi import lif

TITLE = "Le loup et le renard"
SUBTITLE = "Un conte de la foret"
ITEM = "clef"
ITEM_TITLE = "La clef du moulin"
SOUVENIR = "meule"
SOUVENIR_TITLE = "La meule"
# The parts the story runs through, in the order its reader numbers them.
CHAPTERS = (
    "Autour de la maison",
    "Ou vont le loup et le renard ?",
    "Le pont",
    "Le moulin",
    "Nouvel objet !",
    "Souvenir !",
    "Fin",
)

FRAME = bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes(413)
MP3 = FRAME * 6

MAIN_LUA = """
function IntroCard()
    Global.load_module("title-card", "").display({
        title = "Le loup et le renard",
        subtitle = "Un conte de la foret",
        audio = "title_card.mp3",
        img = "title_card.lif",
        cb = Start
    })
end

function LoadStartFunction()
    Global.loadBranch("Mini-Story")
    Global.current_branch["A01"]()
end

function DisplayInventory(backTarget)
    Global.load_module("collection", "").create({
        title = "La besace du loup",
        items = Global.sortCollectionTable(state.inventory),
        back_cb = Start
    })
end

function setup()
    Global = require("global")
    Global.setDefaultAudioPlayerCover("player_cover.lif", "script/empty.lif", "player_fg.lif")
    Global.progression.create({ totalChapters = 3, backBehavior = Start })
    InitVariables()
    IntroCard()
end

function Start()
    local items = {}
    table.insert(items, {
        label = "Demarrer l'histoire",
        cb = LoadStartFunction,
        img = "start.lif",
        audio = "start.mp3"
    })
    table.insert(items, { label = "La besace du loup", cb = DisplayInventory, img = "besace.lif" })
    Global.load_module("list-choice", "1_0_0").create({ choices = items })
end

function RestartStory()
    LoadStartFunction()
end

function EndStory()
    Start()
end

function InitVariables()
    Global.loadResource("Mini-Inventory").InitVariables()
end
"""

BRANCH_LUA = """
local Mini_Story = {}

function Mini_Story.A01()
    Global.progression.setProgression({
        currentFunction = "A01",
        ischapter = true,
        chapterData = {
            label = "Autour de la maison",
            order = 1,
            audio = "titre_A01.mp3",
            img = "titre_chapitre.lif",
            cb = "A01"
        }
    })
    Global.load_module("audio-player", "1_0_0").create({
        song_name = "Autour de la maison",
        audio_path = "A01.mp3",
        callback = Mini_Story.A01_list
    })
end

function Mini_Story.A01_list()
    Global.progression.setProgression({ currentFunction = "A01_list" })
    Global.load_module("list-choice", "1_0_0").create({
        title = "Ou vont le loup et le renard ?",
        title_audio = "A01_list.mp3",
        choices = {
            { label = "Le pont", audio = "A01_list_ch1.mp3", img = "A01_list_ch1.lif", cb = Mini_Story.A02 },
            { label = "Le moulin", audio = "A01_list_ch2.mp3", img = "A01_list_ch2.lif", cb = Mini_Story.A03 }
        }
    })
end

function Mini_Story.A02()
    Global.progression.setProgression({
        currentFunction = "A02",
        ischapter = true,
        chapterData = {
            label = "Le pont",
            order = 2,
            audio = "titre_A02.mp3",
            img = "titre_chapitre.lif",
            cb = "A02"
        }
    })
    Global.load_module("audio-player", "1_0_0").create({
        song_name = "Le pont",
        audio_path = "A02.mp3",
        callback = Mini_Story.A02_hnotif
    })
end

function Mini_Story.A02_hnotif()
    state.inventory.clef.saved.hidden = false
    Global.load_module("horizontal-notification", "").create({
        upText = "Nouvel objet !",
        title = "La clef du moulin",
        buttonText = "Continuer",
        audio = "ajout_clef.mp3",
        image = "A02_hnotif.lif",
        anim = 1,
        cb = Mini_Story.A03
    })
end

function Mini_Story.A03()
    Global.progression.setProgression({
        currentFunction = "A03",
        ischapter = true,
        chapterData = {
            label = "Le moulin",
            order = 3,
            audio = "titre_A03.mp3",
            img = "titre_chapitre.lif",
            cb = "A03"
        }
    })
    Global.load_module("audio-player", "1_0_0").create({
        song_name = "Le moulin",
        audio_path = "A03.mp3",
        callback = Mini_Story.Condition_A03
    })
end

function Mini_Story.Condition_A03()
    if (state.compendium.meule.notification.A02_played and state.compendium.meule.saved.locked) then
        Mini_Story.Condition_A03_bis()
    else
        Mini_Story.Fin()
    end
end

function Mini_Story.Condition_A03_bis()
    if (state.inventory.clef.saved.hidden) then
        Mini_Story.A03_hnotif()
    else
        Mini_Story.Fin()
    end
end

function Mini_Story.A03_hnotif()
    state.compendium.meule.saved.locked = false
    Global.load_module("horizontal-notification", "").create({
        upText = state.compendium.meule.notification.notif_title,
        title = state.compendium.meule.notification.notif_text,
        buttonText = "Continuer",
        audio = state.compendium.meule.notification.notif_audio,
        image = state.compendium.meule.notification.notif_image,
        anim = 1,
        cb = Mini_Story.Fin
    })
end

function Mini_Story.Fin()
    Global.load_module("modal-info", "0_9_0").create({
        title = "Fin",
        message = "Le loup et le renard rentrent chez eux.",
        audio = "fin.mp3",
        image_path = "fin.lif",
        primary_button_text = "Recommencer",
        primary_button_cb = RestartStory,
        secondary_button_text = "Retour au menu",
        secondary_button_cb = EndStory
    })
end
"""

INVENTORY_LUA = """
local Mini_Inventory = {}

function Mini_Inventory.InitVariables()
    if (state.inventory == nil) then
        state.inventory = {}

        state.inventory.clef = {
            title = "La clef du moulin",
            description = "Une clef trouvee sous le pont.",
            order = 2,
            audio = "titre_inv_clef.mp3",
            img = "titre_inv_clef.lif",
            saved = {
                hidden = true
            }
        }
    end

    if (state.compendium == nil) then
        state.compendium = {}

        state.compendium.meule = {
            title = "La meule",
            order = 1,
            img = "titre_inv_meule.lif",
            saved = {
                locked = true
            },
            notification = {
                notif_title = "Souvenir !",
                notif_text = "La meule du moulin",
                notif_audio = "ajout_meule.mp3",
                notif_image = "A03_hnotif.lif",
                A02_played = false
            }
        }
    end
end
"""

# The pictures the story ships, at the sizes the store's own player draws them in.
PICTURES = {
    "title_card.lif": (116, 120, (38, 66, 92)),
    "thumbnail.lif": (104, 136, (38, 66, 92)),
    "titre_chapitre.lif": (60, 65, (214, 176, 66)),
    "player_cover.lif": (110, 142, (66, 96, 122)),
    "start.lif": (104, 136, (96, 122, 88)),
    "besace.lif": (104, 136, (122, 96, 66)),
    "A01_list_ch1.lif": (104, 136, (72, 108, 142)),
    "A01_list_ch2.lif": (104, 136, (142, 108, 72)),
    "A02_hnotif.lif": (110, 142, (188, 154, 62)),
    "A03_hnotif.lif": (110, 142, (96, 142, 118)),
    "fin.lif": (110, 142, (148, 74, 74)),
    "titre_inv_clef.lif": (128, 128, (206, 178, 92)),
    "titre_inv_meule.lif": (128, 128, (120, 152, 128)),
}

# Every sound the scripts name, in the order the scripts name them.
SOUNDS = (
    "title_card.mp3",
    "start.mp3",
    "titre_A01.mp3",
    "A01.mp3",
    "A01_list.mp3",
    "A01_list_ch1.mp3",
    "A01_list_ch2.mp3",
    "titre_A02.mp3",
    "A02.mp3",
    "ajout_clef.mp3",
    "titre_A03.mp3",
    "A03.mp3",
    "ajout_meule.mp3",
    "fin.mp3",
    "titre_inv_clef.mp3",
)


def scripts() -> dict[str, str]:
    """The Lua the story ships, under the names its folder holds them plain."""
    return {
        "main.lua": MAIN_LUA,
        "script/Mini-Story.lua": BRANCH_LUA,
        "script/Mini-Inventory.lua": INVENTORY_LUA,
    }


def files() -> dict[str, bytes]:
    """Every file of the story folder, under the names a pack of ours would hold them under."""
    out: dict[str, bytes] = {
        "info.plain": f"{TITLE}\n{TITLE}\n123345\n{TITLE}".encode(),
        "version": b"1",
    }
    out.update({name: text.encode() for name, text in scripts().items()})
    for name, (width, height, colour) in PICTURES.items():
        out[f"img/{name}"] = lif.encode(Image.new("RGB", (width, height), colour))
    out.update({f"sounds/{name}": MP3 for name in SOUNDS})
    return out


def folder(dest: Path) -> Path:
    """The story as `unpack` hands it over: every file plain, in the folder of its own."""
    root = Path(dest)
    for name, data in files().items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root
