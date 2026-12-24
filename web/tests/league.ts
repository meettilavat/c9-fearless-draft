/** Two teams of the made-up league (see demo.py) and the public list of champion names. Nothing here is match data. */
import type { Known, Person } from '../src/lib/pools.ts'
import type { Role, Who } from '../src/lib/api.ts'

const ROLES: Role[] = ['top', 'jungle', 'mid', 'bot', 'support']
const line = (who: Who, first: number, names: string) => names.split(' ').map((name, i): Person => ({ id: `p${first + i}`, name, role: ROLES[i], who }))

export const CHAMPIONS = `Aatrox, Ahri, Akali, Alistar, Ambessa, Amumu, Anivia, Annie, Aphelios, Ashe, Aurelion Sol, Aurora, Azir, Bard, Blitzcrank, Brand, Braum,
Caitlyn, Camille, Cassiopeia, Cho'Gath, Corki, Darius, Diana, Dr. Mundo, Draven, Ekko, Elise, Ezreal, Fiddlesticks, Fiora, Galio, Gangplank, Garen, Gnar,
Gragas, Graves, Gwen, Hecarim, Hwei, Irelia, Ivern, Janna, Jarvan IV, Jax, Jayce, Jhin, Jinx, K'Sante, Kai'Sa, Kalista, Karma, Karthus, Kassadin, Kennen,
Kha'Zix, Kindred, Kled, Kog'Maw, LeBlanc, Lee Sin, Leona, Lillia, Lissandra, Lucian, Lulu, Lux, Malphite, Malzahar, Maokai, Mel, Milio, Miss Fortune,
Mordekaiser, Morgana, Naafiri, Nami, Nasus, Nautilus, Neeko, Nidalee, Nilah, Nocturne, Olaf, Orianna, Ornn, Pantheon, Poppy, Pyke, Qiyana, Quinn, Rakan,
Rammus, Rek'Sai, Rell, Renata Glasc, Renekton, Riven, Rumble, Ryze, Sejuani, Senna, Seraphine, Sett, Shen, Shyvana, Singed, Sion, Sivir, Skarner, Smolder,
Sona, Soraka, Swain, Sylas, Syndra, Tahm Kench, Taliyah, Talon, Taric, Thresh, Tristana, Trundle, Tryndamere, Twisted Fate, Twitch, Udyr, Urgot, Varus,
Vayne, Veigar, Vex, Vi, Viego, Viktor, Vladimir, Volibear, Warwick, Wukong, Xayah, Xerath, Xin Zhao, Yasuo, Yone, Yorick, Yunara, Yuumi, Zaahen, Zac, Zed,
Zeri, Ziggs, Zilean, Zoe, Zyra`.split(/,\s*/)

export const known: Known = {
  champions: CHAMPIONS,
  unseen: ['Evelynn', 'Heimerdinger', 'Katarina', 'Master Yi', 'Nunu & Willump', "Vel'Koz"],
  people: [...line('us', 0, 'Acorn Anvil Apricot Banjo Barnacle'), ...line('them', 15, 'Fiddle Gadget Goblet Igloo Jigsaw')],
  others: 'Biscuit Bramble Button Candle Clover Compass Cricket Crumpet Domino Dumpling Fennel Kettle Ladder Lemon Marble Mitten Mustard Nutmeg Oatmeal Paddle Parsnip Pebble Pickle Pretzel Pumpkin Puzzle Quill Radish Saddle Skillet Spindle Teapot Thimble Tinsel Turnip Walnut Whisker Wicker Yarrow Zipper'.split(' '),
  teams: { us: 'Copper Foxes', them: 'Lantern Row' },
}
