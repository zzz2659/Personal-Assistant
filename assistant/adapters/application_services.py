"""Desktop bindings for the application use case. No business decisions here."""
from assistant.adapters.application_window import Window
from assistant.adapters.documents.career import extract
from assistant.adapters.internships import discover
from assistant.adapters.storage.career_tools import Records, Accounts, Board


class DesktopApplications:
    def __init__(self, folder):
        self.folder = folder
        self.resume = Records(folder, "career-apply-resume")
        self.jobs = Records(folder, "career-openings")
        self.history = Records(folder, "career-sent")
        self.accounts = Accounts(folder)
        self.board = Board(folder)
        self.window = Window()

    async def search(self, term, url):
        return await discover(term, url)

    def parse(self, pdf):
        return extract(pdf, private=True)

    async def launch(self, account, job):
        await self.window.start(self.folder, account, job)
