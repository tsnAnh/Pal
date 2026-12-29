import PalBotProfile
import PalClient
import PalConnect
import SwiftUI

extension RootView {
    @ViewBuilder
    func destination(_ route: AppRoute) -> some View {
        switch route {
        case .chat(let name):
            if let bot = roster.bot(named: name) {
                ModelHost {
                    chatModels.model(for: bot, links: links, roster: roster)
                } content: {
                    ChatView(model: $0, teach: bots.teach(for: name, displayName: bot.displayName), router: router)
                }
            }
        case .room(let roomID):
            if let room = rooms.room(id: roomID), let service = rooms.service {
                ModelHost {
                    RoomModel(room: room, service: service, rooms: rooms)
                } content: {
                    RoomView(model: $0, roster: roster, router: router)
                }
            }
        case .botProfile(let name):
            ModelHost {
                BotProfileModel(botName: name, services: bots.services, roster: roster, sharer: bots.sharer)
            } content: { profile in
                ModelHost {
                    ConnectedServicesModel(botName: name, services: bots.services)
                } content: {
                    BotProfileView(model: profile, services: $0, router: router)
                }
            }
        case .botThread(let thread):
            ModelHost {
                BotThreadModel(route: thread, connection: model, roster: roster)
            } content: {
                BotThreadView(model: $0)
            }
        case .library, .routines, .computer,
             .slack, .discord, .telegram, .botModel, .botKeys, .botVault, .messagingSettings, .channels, .kanban:
            toolDestination(route)
        }
    }

    @ViewBuilder
    func toolDestination(_ route: AppRoute) -> some View {
        switch route {
        case .library(let name):
            ModelHost {
                LibraryModel(botName: name, services: bots.services)
            } content: {
                LibraryView(model: $0)
            }
        case .routines(let name, let focus):
            ModelHost {
                RoutinesModel(botName: name, services: bots.services, displayName: roster.bot(named: name)?.displayName, focus: focus)
            } content: {
                RoutinesView(model: $0)
            }
        case .computer(let name):
            let bot = roster.bot(named: name)
            ModelHost {
                ComputerModel(botName: name, service: bots.services.computer, openStream: bots.services.openDisplayStream)
            } content: {
                ComputerView(
                    model: $0,
                    teach: bots.teach(for: name, displayName: bot?.displayName ?? name),
                    title: bot?.displayName ?? name,
                    spec: bot?.spec
                )
            }
        case .slack, .discord, .telegram, .botModel, .botKeys, .botVault, .messagingSettings, .channels, .kanban:
            channelDestination(route)
        case .chat, .room, .botProfile, .botThread:
            EmptyView()
        }
    }

    func discordDestination(_ name: String) -> some View {
        DiscordEntryView(
            botName: name,
            displayName: roster.bot(named: name)?.displayName ?? name,
            spec: roster.bot(named: name)?.spec,
            services: bots.services,
            source: ChatInstallSource.make(botName: name, connection: model)
        )
    }

    func channelsDestination(_ name: String) -> some View {
        ModelHost {
            ChannelSettingsModel(client: ChannelSettingsSource.make(botName: name, connection: model))
        } content: {
            ChannelSettingsView(model: $0)
        }
    }

    @ViewBuilder
    func channelDestination(_ route: AppRoute) -> some View {
        switch route {
        case .slack(let name):
            SlackEntryView(
                botName: name,
                displayName: roster.bot(named: name)?.displayName ?? name,
                spec: roster.bot(named: name)?.spec,
                services: bots.services,
                source: ChatInstallSource.make(botName: name, connection: model)
            )
        case .discord(let name):
            discordDestination(name)
        case .telegram(let name):
            let displayName = roster.bot(named: name)?.displayName ?? name
            ModelHost {
                TelegramModel(botName: name, displayName: displayName, services: bots.services)
            } content: {
                TelegramView(model: $0)
            }
        case .botModel(let name):
            let displayName = roster.bot(named: name)?.displayName ?? name
            ModelHost {
                BotModelsModel(client: bots.services.models(name), profile: name, surfaces: bots.services.surfaces)
            } content: {
                BotModelView(model: $0, displayName: displayName)
            }
        case .botKeys(let name):
            let displayName = roster.bot(named: name)?.displayName ?? name
            ModelHost {
                BotKeysModel(service: bots.services.keys, profile: name, surfaces: bots.services.surfaces)
            } content: {
                BotKeysScreen(model: $0, displayName: displayName, spec: roster.bot(named: name)?.spec)
            }
        case .botVault(let name):
            VaultScreen(hub: hub, profile: name, back: router.pop)
                .environment(\.sheetChromeHostedInNavigation, true)
        case .messagingSettings(let name):
            let displayName = roster.bot(named: name)?.displayName ?? name
            ModelHost {
                MessagingSettingsModel(botName: name, displayName: displayName, services: bots.services)
            } content: {
                MessagingSettingsView(model: $0)
            }
        case .channels(let name):
            channelsDestination(name)
        case .kanban:
            KanbanPushedSurface(connection: model, roster: roster, back: router.pop)
        case .chat, .room, .botProfile, .botThread, .library, .routines, .computer:
            EmptyView()
        }
    }
}
