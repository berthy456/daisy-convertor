{
  meta = {
    title = "Une vie",
    subtitle = "Maupassant"
  },
  totalChapters = 3,
  start = {
    action = "m",
    index = 0
  },
  title = {
    image = "title.lif",
    audio = "title.mp3"
  },
  inventory = {
    {
      image = "item.lif",
      name = "clé"
    }
  },
  stages = {
    m0 = {
      image = "m0.lif",
      audio = "c0.mp3",
      ok = {
        action = "s0",
        index = 0
      },
      ctrl = {
        ok = true,
        home = true,
        autoplay = false
      },
      text = "Partie 0",
      role = "chapter"
    },
    s0 = {
      audio = "s0.mp3",
      ok = {
        action = "m",
        index = 1
      },
      reset = nil
    }
  },
  actions = {
    m = {
      {
        stage = "m0"
      },
      {
        stage = "m1",
        cond = {
          {
            chapter = 2
          }
        }
      }
    }
  },
  selector = "carousel",
  wait = 1.25,
  ["odd key"] = "quoted",
  ["end"] = "ligne\nfin"
}